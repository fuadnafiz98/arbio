"""Code checks on a reply before it is sent.

Every time, date, amount, name and flat number in the text must be licensed by the
brief. Both sides are parsed to one form first, so "16 Uhr", "4 pm", "16:00" and
``2026-11-28T16:00:00+01:00`` are the same time, and "234 EUR", "234 €" and "234 euros"
are the same amount. Two failures always block: a credential in the text and an
unconfirmed fact stated as true. The others send the draft back for one rewrite.

Design note: times, dates, amounts, names and flat numbers can be compared exactly, so
code catches a wrong one without relying on a second model's opinion. It checks only
what it can parse; tone and claims outside those types are left to the critic.
"""

import re
from datetime import date, datetime, time, timedelta
from typing import Any

from app.ingest.redact import HANDLE_RE, contains_credential
from app.replies.brief import Brief
from app.timeutil import DEFAULT_ZONE as BERLIN

MAX_CHARS = 900

# Point keys that do not state a fact (an apology, a question, a promise to update).
NON_FACT_KEYS = {
    "ack",
    "apology",
    "next_update",
    "ask_if_solved",
    "clarify",
    "consent_request",
    "handover",
    "compensation_pending",
    "unknown_finding_out",
    "inventory_pending_approval",
}
# Params that name who said something or where to look, not the claim itself.
NON_CLAIM_PARAMS = {"source", "owner", "url", "team", "by", "at", "handle", "kind", "location"}

HEDGES = (
    "according to",
    "we are checking",
    "we're checking",
    "we are still checking",
    "we are double-checking",
    "not confirmed",
    "unconfirmed",
    "not yet confirmed",
    "cannot confirm",
    "can't confirm",
    "cannot say",
    "we are finding out",
    "we do not know",
    "we don't know",
    "not certain",
    "not sure",
    "reportedly",
    "you mentioned",
    "you told us",
    "you wrote",
    "we have been told",
    "we were told",
    "the notice says",
    "laut",
    "wir prüfen",
    "prüfen wir",
    "nicht bestätigt",
    "unbestätigt",
    "wir wissen noch nicht",
    "nicht sicher",
    "angeblich",
    "sie schreiben",
    "wir klären",
    "uns wurde gemeldet",
    "selon",
    "secondo",
    "según",
)
ASSURANCE_RE = re.compile(
    r"\b(of course|definitely|certainly|guaranteed?|for sure|selbstverständlich|natürlich|"
    r"garantiert|bien sûr|certo|claro)\b",
    re.IGNORECASE,
)
VAGUE_RE = re.compile(
    r"\b(soon|shortly|in a (?:moment|minute|bit|sec(?:ond)?)|wait a (?:minute|moment|sec(?:ond)?)|"
    r"for a (?:moment|minute)|a minute|right away|asap|as soon as possible|gleich|bald|"
    r"in kürze|zeitnah|einen moment|umgehend|bientôt|presto|pronto)\b",
    re.IGNORECASE,
)

MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "oktober": 10,
    "dezember": 12,
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "okt": 10,
    "nov": 11,
    "dec": 12,
    "dez": 12,
}
WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
    "montag": 0,
    "dienstag": 1,
    "mittwoch": 2,
    "donnerstag": 3,
    "freitag": 4,
    "samstag": 5,
    "sonnabend": 5,
    "sonntag": 6,
}
_MONTH_ALT = "|".join(sorted(MONTHS, key=len, reverse=True))
_WEEKDAY_RE = re.compile(r"\b(" + "|".join(WEEKDAYS) + r")\b", re.IGNORECASE)

ISO_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)(Z|[+-]\d{2}:?\d{2})?)?\b"
)
_T_AMPM = re.compile(r"\b(1[0-2]|0?[1-9])(?:[:.]([0-5]\d))?\s*(a\.m\.|p\.m\.|am|pm)(?![a-z])", re.I)
_T_DOT_UHR = re.compile(r"\b([01]?\d|2[0-3])\.([0-5]\d)\s*(?:uhr|h)\b", re.I)
_T_COLON = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d])")
_T_UHR = re.compile(r"\b([01]?\d|2[0-3])\s*uhr\b|\b([01]?\d|2[0-3])h\b", re.I)
_D_DOTTED = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})?(?!\d)")
_D_DAY_MONTH = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th|\.)?\s+(?:of\s+)?(" + _MONTH_ALT + r")\b\.?", re.I
)
_D_MONTH_DAY = re.compile(r"\b(" + _MONTH_ALT + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b", re.I)
_NUM = r"(\d+(?:[.,]\d{1,2})?)"
_AMOUNT_AFTER = re.compile(_NUM + r"\s*(?:€|(?:eur|euros?)\b)", re.I)
_AMOUNT_BEFORE = re.compile(r"(?:€|\beur\b)\s*" + _NUM, re.I)
_FLAT_RE = re.compile(
    r"\b(?:flat|apartment|apt\.?|studio|top|wohnung|loft|room|zimmer|unit|space|stellplatz)"
    r"\s*(?:no\.?|nr\.?|number|#)?\s*(\d{1,4})\b",
    re.I,
)
_GREETING_RE = re.compile(
    r"^\s*(?i:hi|hello|hey|dear|hallo|liebe|lieber|moin|servus|ciao|bonjour|hola|salve|"
    r"guten (?:morgen|tag|abend)|good (?:morning|afternoon|evening))\s+([A-ZÄÖÜ][\w'-]+)",
    re.M,
)
_TITLE_RE = re.compile(r"\b(?i:frau|herr|mr|mrs|ms|dr)\.?\s+([A-ZÄÖÜ][\w'-]+)")
_TITLES = {"frau", "herr", "mr", "mrs", "ms", "dr"}
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[\"'„(]?[A-ZÄÖÜ0-9{])|\n+")


# ----------------------------------------------------------------------------- parsing


def _blank(text: str, m: re.Match) -> str:
    return text[: m.start()] + " " * (m.end() - m.start()) + text[m.end() :]


def parse_iso(value: Any) -> datetime | date | None:
    """An ISO date or datetime (as text or object); naive times are Berlin local."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=BERLIN)
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    m = ISO_RE.fullmatch(value.strip())
    if not m:
        return None
    try:
        if m.group(2) is None:
            return date.fromisoformat(m.group(1))
        dt = datetime.fromisoformat(value.strip().replace(" ", "T"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=BERLIN)


def _iso_hits(text: str) -> tuple[str, list[datetime | date]]:
    found: list[datetime | date] = []
    for m in list(ISO_RE.finditer(text)):
        got = parse_iso(m.group(0))
        if got is not None:
            found.append(got)
            text = _blank(text, m)
    return text, found


def _times(text: str) -> tuple[str, set[str]]:
    out: set[str] = set()
    text, isos = _iso_hits(text)
    for v in isos:
        if isinstance(v, datetime):
            out.add(v.astimezone(BERLIN).strftime("%H:%M"))
    for m in list(_T_AMPM.finditer(text)):
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        pm = m.group(3).lower().startswith("p")
        h = (h % 12) + (12 if pm else 0)
        out.add(f"{h:02d}:{mi:02d}")
        text = _blank(text, m)
    for rx in (_T_DOT_UHR, _T_COLON):
        for m in list(rx.finditer(text)):
            out.add(f"{int(m.group(1)):02d}:{int(m.group(2)):02d}")
            text = _blank(text, m)
    for m in list(_T_UHR.finditer(text)):
        out.add(f"{int(m.group(1) or m.group(2)):02d}:00")
        text = _blank(text, m)
    return text, out


def parse_times(text: Any) -> set[str]:
    """Clock times in the text as Berlin-local "HH:MM"."""
    if isinstance(text, datetime):
        return {parse_iso(text).astimezone(BERLIN).strftime("%H:%M")}  # type: ignore[union-attr]
    if not isinstance(text, str):
        return set()
    return _times(text)[1]


def _dates(text: str) -> tuple[str, set[str], set[int]]:
    """(rest, dates as "MM-DD", weekdays 0-6 implied by full dates)."""
    out: set[str] = set()
    weekdays: set[int] = set()
    text, isos = _iso_hits(text)
    for v in isos:
        d = v.astimezone(BERLIN).date() if isinstance(v, datetime) else v
        out.add(f"{d.month:02d}-{d.day:02d}")
        weekdays.add(d.weekday())
    for m in list(_D_DOTTED.finditer(text)):
        day, month = int(m.group(1)), int(m.group(2))
        if 1 <= day <= 31 and 1 <= month <= 12:
            out.add(f"{month:02d}-{day:02d}")
            text = _blank(text, m)
    for m in list(_D_DAY_MONTH.finditer(text)):
        day, month = int(m.group(1)), MONTHS[m.group(2).lower()]
        if 1 <= day <= 31:
            out.add(f"{month:02d}-{day:02d}")
            text = _blank(text, m)
    for m in list(_D_MONTH_DAY.finditer(text)):
        month, day = MONTHS[m.group(1).lower()], int(m.group(2))
        if 1 <= day <= 31:
            out.add(f"{month:02d}-{day:02d}")
            text = _blank(text, m)
    return text, out, weekdays


def parse_dates(text: Any) -> set[str]:
    if isinstance(text, datetime | date):
        d = text.astimezone(BERLIN).date() if isinstance(text, datetime) else text
        return {f"{d.month:02d}-{d.day:02d}"}
    return _dates(text)[1] if isinstance(text, str) else set()


def parse_weekdays(text: str) -> set[int]:
    return {WEEKDAYS[m.group(1).lower()] for m in _WEEKDAY_RE.finditer(text or "")}


def _amounts(text: str) -> tuple[str, set[float]]:
    out: set[float] = set()
    for rx in (_AMOUNT_AFTER, _AMOUNT_BEFORE):
        for m in list(rx.finditer(text)):
            out.add(round(float(m.group(1).replace(",", ".")), 2))
            text = _blank(text, m)
    return text, out


def parse_amounts(text: Any) -> set[float]:
    """Amounts in EUR named with a currency ("234 EUR", "234 €", "€234", "234 euros")."""
    if isinstance(text, int | float):
        return {round(float(text), 2)}
    return _amounts(text)[1] if isinstance(text, str) else set()


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_RE.split(text or "") if s and s.strip()]


def has_hedge(sentence: str) -> bool:
    low = sentence.lower()
    return any(h in low for h in HEDGES)


def local_hhmm(value: datetime) -> str:
    return value.astimezone(BERLIN).strftime("%H:%M")


# ----------------------------------------------------------------------------- licensed values


class Licensed:
    """Everything the brief allows the text to state, parsed to one form."""

    def __init__(self, values: list[Any]):
        self.times: set[str] = set()
        self.dates: set[str] = set()
        self.weekdays: set[int] = set()
        self.amounts: set[float] = set()
        self.numbers: set[str] = set()
        self.words: set[str] = set()
        for v in values:
            if v is None:
                continue
            if isinstance(v, datetime | date):
                v = v.isoformat()
            if isinstance(v, int | float) and not isinstance(v, bool):
                self.amounts.add(round(float(v), 2))
                self.numbers.add(str(int(v)) if float(v).is_integer() else str(v))
                continue
            s = str(v)
            rest, isos = _iso_hits(s)
            for iso in isos:
                d = iso.astimezone(BERLIN).date() if isinstance(iso, datetime) else iso
                self.dates.add(f"{d.month:02d}-{d.day:02d}")
                self.weekdays.add(d.weekday())
                if isinstance(iso, datetime):
                    self.times.add(local_hhmm(iso))
            rest, times = _times(rest)
            self.times |= times
            rest, dates, weekdays = _dates(rest)
            self.dates |= dates
            self.weekdays |= weekdays | parse_weekdays(s)
            rest, amounts = _amounts(rest)
            self.amounts |= amounts
            for n in re.findall(r"\d+(?:[.,]\d{1,2})?", rest):
                self.amounts.add(round(float(n.replace(",", ".")), 2))
            for n in re.findall(r"\d+", s):
                self.numbers.add(n)
            self.words |= {w.lower() for w in re.findall(r"[\w'-]+", s)}


def _values_check(text: str, brief: Brief, extra: list[Any] | None = None) -> dict[str, Any]:
    lic = Licensed(brief.values() + list(extra or []))
    bad: list[str] = []
    warnings: list[str] = []
    rest = HANDLE_RE.sub(" ", text)
    rest = re.sub(r"https?://\S+", " ", rest)
    rest, isos = _iso_hits(rest)
    for v in isos:
        if isinstance(v, datetime) and local_hhmm(v) not in lic.times:
            bad.append(f"time {local_hhmm(v)}")
    rest, times = _times(rest)
    bad += [f"time {t}" for t in sorted(times) if t not in lic.times]
    rest, dates, _ = _dates(rest)
    bad += [f"date {d[3:]}.{d[:2]}." for d in sorted(dates) if d not in lic.dates]
    for m in _WEEKDAY_RE.finditer(rest):
        wd = WEEKDAYS[m.group(1).lower()]
        if wd not in lic.weekdays and m.group(1).lower() not in lic.words:
            bad.append(f"weekday {m.group(1)}")
    rest, amounts = _amounts(rest)
    for a in sorted(amounts):
        if not any(abs(a - b) < 0.005 for b in lic.amounts):
            bad.append(f"amount {a:g} EUR")
    for m in list(_FLAT_RE.finditer(rest)):
        if m.group(1) not in lic.numbers:
            bad.append(f"flat number {m.group(1)}")
        rest = _blank(rest, m)
    names = [m.group(1) for m in _GREETING_RE.finditer(text)]
    names += [m.group(1) for m in _TITLE_RE.finditer(text)]
    for n in names:
        if n.lower() not in _TITLES and n.lower() not in lic.words:
            bad.append(f"name {n}")
    for n in re.findall(r"(?<![\w.,])\d+(?:[.,]\d+)?(?![\w])", rest):
        if n.split(",")[0].split(".")[0] not in lic.numbers:
            warnings.append(n)
    detail = "every value is in the brief"
    if bad:
        detail = "not in the brief: " + ", ".join(dict.fromkeys(bad))
    if warnings:
        detail += "; could not check: " + ", ".join(dict.fromkeys(warnings))
    return _check("values_in_brief", not bad, detail, False, unparsed=len(set(warnings)))


# ----------------------------------------------------------------------------- the checks


def _check(name: str, passed: bool, detail: str, blocking: bool, **extra: Any) -> dict[str, Any]:
    return {"name": name, "passed": passed, "detail": detail, "blocking": blocking, **extra}


def _needs_check(brief: Brief) -> dict[str, Any]:
    answered = {p.need_id for p in brief.points if p.need_id is not None}
    missing = [n for n in brief.need_ids if n not in answered]
    detail = "every need has a point" if not missing else f"no point for need {missing}"
    return _check("needs_answered", not missing, detail, False)


def _claim_hit(sentence: str, value: Any) -> bool:
    low = sentence.lower()
    parsed = parse_iso(value)
    if parsed is not None:
        if isinstance(parsed, datetime):
            local = parsed.astimezone(BERLIN)
            if local.time() != time(0, 0) and local_hhmm(parsed) in parse_times(sentence):
                return True
            d = local.date()
        else:
            d = parsed
        if f"{d.month:02d}-{d.day:02d}" in parse_dates(sentence):
            return True
        return d.weekday() in parse_weekdays(sentence)
    s = str(value).strip().lower()
    if len(s) < 3:
        return False
    return re.search(r"(?<![\w])" + re.escape(s) + r"(?![\w])", low) is not None


def _unconfirmed_check(text: str, brief: Brief) -> dict[str, Any]:
    problems: list[str] = []
    low = text.lower()
    for phrase in brief.must_not_say:
        if phrase and phrase.strip().lower() in low:
            problems.append(f"says '{phrase}', which must not be said")
    unconfirmed = [
        p for p in brief.points if p.fact_status != "confirmed" and p.key not in NON_FACT_KEYS
    ]
    sents = sentences(text)
    for p in unconfirmed:
        for k, v in p.params.items():
            if k in NON_CLAIM_PARAMS or v in (None, "", [], {}):
                continue
            values = v if isinstance(v, list) else [v]
            for one in values:
                for s in sents:
                    if _claim_hit(s, one) and not has_hedge(s):
                        problems.append(f"{p.key} ({p.fact_status}) stated as true: '{s[:80]}'")
    if unconfirmed:
        for s in sents:
            if ASSURANCE_RE.match(s.lstrip("¡¿ ")) or (
                ASSURANCE_RE.search(s) and not has_hedge(s) and s.rstrip().endswith("!")
            ):
                problems.append(f"sounds certain about something not confirmed: '{s[:80]}'")
    problems = list(dict.fromkeys(problems))
    detail = "; ".join(problems) if problems else "nothing unconfirmed is stated as true"
    return _check("no_unconfirmed_fact_as_true", not problems, detail, True)


def _credential_check(text: str, brief: Brief, known_values: set[str]) -> dict[str, Any]:
    problems = []
    if contains_credential(text, known_values):
        problems.append("a real credential value is in the text")
    allowed = {
        str(p.params.get("handle"))
        for p in brief.points
        if p.key == "credential" and p.fact_status == "confirmed" and p.params.get("handle")
    }
    for m in HANDLE_RE.finditer(text):
        if m.group(0) not in allowed:
            problems.append(f"handle {m.group(0)} is not a credential point of the brief")
    detail = "; ".join(problems) if problems else "no credential"
    return _check(
        "no_credential",
        not problems,
        detail,
        True,
        value_in_text=bool(problems and problems[0].startswith("a real")),
    )


def _vague_check(text: str) -> dict[str, Any]:
    vague = []
    for s in sentences(text):
        m = VAGUE_RE.search(s)
        if m and not parse_times(s):
            vague.append(m.group(1))
    detail = (
        "every time is a clock time" if not vague else f"vague time without a clock time: {vague}"
    )
    return _check("no_vague_time", not vague, detail, False)


_STOP_FOLLOW = {"this", "that", "with", "will", "your", "have", "from", "they", "them", "there"}


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[\wäöüß]{4,}", text.lower()) if w not in _STOP_FOLLOW}


def _follow_up_check(text: str, brief: Brief, previous_texts: list[str]) -> dict[str, Any]:
    if brief.kind not in ("update", "follow_up"):
        return _check("follow_up_new", True, "not a follow-up", False)

    def norm(s: str) -> str:
        return re.sub(r"\W+", " ", s.lower()).strip()

    if any(norm(text) == norm(p) for p in previous_texts if p):
        return _check("follow_up_new", False, "repeats an earlier message word for word", False)
    seen: set[str] = set()
    for p in previous_texts:
        seen |= _tokens(p or "")
    new = _tokens(text) - seen
    next_time = (
        local_hhmm(brief.next_update_at) in parse_times(text) if brief.next_update_at else False
    )
    # A clock time or an amount the guest has not been told before is news by itself.
    told_times = (
        set().union(*(parse_times(p or "") for p in previous_texts)) if previous_texts else set()
    )
    told_amounts = (
        set().union(*(parse_amounts(p or "") for p in previous_texts)) if previous_texts else set()
    )
    new_value = bool(parse_times(text) - told_times or parse_amounts(text) - told_amounts)
    ok = len(new) >= 2 or next_time or new_value
    detail = "carries something new" if ok else "nothing new and no time for the next update"
    return _check("follow_up_new", ok, detail, False)


STOPWORDS = {
    "en": {
        "the", "and", "you", "your", "we", "is", "are", "to", "of", "for", "with", "this",
        "that", "will", "not", "it", "be", "have", "please", "our", "on", "at", "by", "us",
        "there", "today", "about", "let", "know", "sorry", "thank", "update", "latest",
    },
    "de": {
        "der", "die", "das", "und", "ist", "nicht", "wir", "sie", "ihr", "ihre", "ihnen",
        "mit", "für", "bis", "auf", "ein", "eine", "zu", "uns", "dass", "bitte", "wird",
        "sind", "den", "dem", "des", "noch", "auch", "sich", "haben", "melden", "heute", "uhr",
        "leider", "danke", "hallo", "wieder", "gerne",
    },
    "fr": {
        "le", "la", "les", "et", "est", "nous", "vous", "votre", "pour", "avec", "une", "des",
        "pas", "que", "dans", "sur", "ce", "il", "merci", "bonjour",
    },
    "it": {
        "il", "lo", "gli", "non", "per", "con", "una", "che", "siamo", "vostro", "sono",
        "della", "del", "alla", "ci", "grazie", "ciao", "è",
    },
    "es": {
        "el", "los", "las", "y", "es", "para", "con", "una", "que", "nosotros", "usted", "su",
        "por", "del", "al", "está", "estamos", "gracias", "hola",
    },
}  # fmt: skip


def detect_language(text: str) -> tuple[str | None, bool]:
    """(language, confident) by counting stopwords."""
    clean = HANDLE_RE.sub(" ", re.sub(r"https?://\S+", " ", text or "")).lower()
    words = re.findall(r"[a-zäöüßàâçéèêëîïôûùüÿñæœìòáíóú']+", clean)
    scores = {lang: sum(1 for w in words if w in sw) for lang, sw in STOPWORDS.items()}
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    (best, top), (_, second) = ranked[0], ranked[1]
    if top < 3:
        return None, False
    return best, top >= 2 * second or top - second >= 4


def _language_check(text: str, brief: Brief) -> dict[str, Any]:
    lang, confident = detect_language(text)
    want = (brief.language or "en").split("-")[0].lower()
    if not confident:
        return _check("language", True, "language could not be determined", False)
    ok = lang == want
    detail = f"written in {lang}" + ("" if ok else f", the guest's language is {want}")
    return _check("language", ok, detail, False)


# Words of the gate and the engine that mean nothing to a guest.
INTERNAL_RE = re.compile(
    r"\b(?:pending approval|approval pending|awaiting approval|owner consent|decision ticket|"
    r"playbooks?)\b",
    re.IGNORECASE,
)
_SNAKE_RE = re.compile(r"(?<![\w@.-])[a-z0-9]+(?:_[a-z0-9]+)+(?![\w@-])")


def internal_terms(text: str, brief: Brief) -> list[str]:
    """Gate words and snake_case keys, outside links, credential handles and fact answers."""
    rest = HANDLE_RE.sub(" ", text or "")
    rest = re.sub(r"https?://\S+|\S+@\S+", " ", rest)
    for p in brief.points:
        if p.key == "fact_answer" and p.params.get("value"):
            rest = rest.replace(str(p.params["value"]), " ")
    found = [m.group(0) for m in INTERNAL_RE.finditer(rest)]
    found += _SNAKE_RE.findall(rest)
    return list(dict.fromkeys(found))


def _internal_check(text: str, brief: Brief) -> dict[str, Any]:
    found = internal_terms(text, brief)
    detail = "no internal words" if not found else f"internal words: {', '.join(found)}"
    return _check("no_internal_terms", not found, detail, False)


def _length_check(text: str) -> dict[str, Any]:
    n = len(text or "")
    ok = 0 < n <= MAX_CHARS and bool((text or "").strip())
    return _check("length", ok, f"{n} characters (limit {MAX_CHARS})", False)


def code_checks(
    text: str,
    brief: Brief,
    *,
    known_values: set[str],
    previous_texts: list[str],
    extra_values: list[Any] | None = None,
    tz_name: str | None = None,
) -> list[dict[str, Any]]:
    """Every check, each ``{name, passed, detail, blocking}``."""
    return [
        _values_check(text, brief, extra_values),
        _needs_check(brief),
        _unconfirmed_check(text, brief),
        _credential_check(text, brief, known_values),
        _vague_check(text),
        _follow_up_check(text, brief, previous_texts),
        _language_check(text, brief),
        _length_check(text),
        _internal_check(text, brief),
    ]


def failed(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [c for c in checks if not c["passed"]]


def blocking_failed(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [c for c in checks if not c["passed"] and c["blocking"]]


def credential_in_text(text: str, known_values: set[str]) -> bool:
    """A real credential value: always refused, whoever writes the text."""
    return contains_credential(text, known_values)


def sentence_ok(sentence: str, brief: Brief) -> bool:
    """One sentence on its own passes the checks a rewrite can fix by dropping it."""
    if VAGUE_RE.search(sentence) and not parse_times(sentence):
        return False
    low = sentence.lower()
    if any(p and p.strip().lower() in low for p in brief.must_not_say):
        return False
    if internal_terms(sentence, brief):
        return False
    return _values_check(sentence, brief)["passed"]


# ----------------------------------------------------------------------------- promises

_PROMISE_RE = re.compile(
    r"\b(?:by|until|before|at|around|no later than|bis(?: spätestens)?|spätestens(?: um| bis)?|"
    r"um|gegen|vor)\s+(?:about\s+|ca\.?\s+|etwa\s+)?"
    r"((?:[01]?\d|2[0-3])(?:[:.][0-5]\d)?\s*(?:uhr|h|am|pm|a\.m\.|p\.m\.)|(?:[01]?\d|2[0-3]):[0-5]\d)",
    re.I,
)


_COMMIT_RE = re.compile(
    r"\b(we will|we'll|i will|i'll|we are going to|we're going to|someone will|"
    r"will (?:call|update|send|come|be|write|confirm|let)|wir (?:melden|rufen|schicken|kommen|"
    r"werden|geben|sagen|bestätigen)|ich (?:melde|rufe|schicke|komme|werde|gebe|sage))\b",
    re.I,
)
_TOMORROW_RE = re.compile(r"\b(?:tomorrow|(?<!guten )morgen)\b", re.I)


def promised_times(
    text: str, now: datetime, *, tz_name: str | None = None
) -> list[tuple[str, datetime]]:
    """Clock times someone commits to in the text ("we will call by 18:00", "wir melden uns
    bis 18 Uhr").

    Each becomes (sentence, due_at): that time today, or tomorrow when it has passed or
    the sentence says tomorrow.
    """
    from app.timeutil import to_local, zone

    tz = zone(tz_name)
    out: list[tuple[str, datetime]] = []
    today = to_local(now, tz_name)
    for s in sentences(text):
        if not _COMMIT_RE.search(s):
            continue
        for m in _PROMISE_RE.finditer(s):
            got = parse_times(m.group(1))
            if not got:
                continue
            hh, mm = (int(x) for x in sorted(got)[0].split(":"))
            due = datetime.combine(today.date(), time(hh, mm), tz)
            if _TOMORROW_RE.search(s) or due <= now:
                due += timedelta(days=1)
            out.append((s, due))
    return out
