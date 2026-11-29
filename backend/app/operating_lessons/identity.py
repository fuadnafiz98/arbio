"""Ground a new coordination identity in the guest's report."""

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field

WorkIntent = Literal["inspect", "repair", "clean", "coordinate"]
CLASSIFICATION_REQUIRED = "awaiting_classification"
KEY_PATTERN = re.compile(r"work:(?:inspect|repair|clean|coordinate):[a-z][a-z-]{1,59}")
_SUBJECT = re.compile(r"[a-z]+(?:[ -][a-z]+){0,5}")
_NON_REPORT = re.compile(
    r"\b(?:in case|what if|if (?:the|our|a|it|we)|was wäre wenn)\b|"
    r"(?:^|[,;:]\s*)falls\b|"
    r"\bfalls\s+(?:der|die|das|ein\w*|unser\w*|ich|wir|sie|es)\b|"
    r"^\s*(?:how (?:do|can|should)|where (?:is|are|do|can|should)|what is|is there|are there|"
    r"do you have|could you tell)\b",
    re.I,
)
_ACKNOWLEDGEMENT = re.compile(
    r"(?:thanks?(?: you)?|thank you|danke|merci|gracias)"
    r"(?: (?:so much|very much|sehr|schön))?(?: (?:for|für|pour|por) [^,;.!?]+)?|"
    r"(?:that(?: is|'s)|it(?: is|'s)) (?:good|nice|helpful) to know|"
    r"that (?:helps|makes sense)|(?:sounds|looks) good|alles klar|gut zu wissen",
    re.I,
)


class AssignmentEvidence(BaseModel):
    subject: str = Field(max_length=60)
    intent: WorkIntent
    source_excerpt: str = Field(min_length=5, max_length=350)
    subject_excerpt: str = Field(min_length=2, max_length=80)
    issue_excerpt: str = Field(min_length=3, max_length=150)


class AssignmentProposal(AssignmentEvidence):
    matching_keys: list[str] = Field(default_factory=list, max_length=10)


def is_coordination_key(work_type: object) -> bool:
    return isinstance(work_type, str) and bool(KEY_PATTERN.fullmatch(work_type))


def assignment_label(work_type: str) -> str:
    _, intent, subject = work_type.split(":")
    return f"{subject.replace('-', ' ')} · {intent}"


def _fold(value: str) -> str:
    return "".join(
        character
        for character in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(character)
    )


def _singular(word: str) -> str:
    if word.endswith(("shes", "ches", "sses", "xes", "zes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")):
        return word[:-1]
    return word


def _subject_signature(value: str) -> str:
    words = re.findall(r"[a-z]+", _fold(value))
    if words and words[0] in {"a", "an", "the", "our", "my", "this", "these", "der", "die", "das"}:
        words = words[1:]
    return "".join([*words[:-1], _singular(words[-1])]) if words else ""


def report_subject_signatures(text: str) -> set[str]:
    words = re.findall(r"[a-z]+", _fold(text))
    signatures = set()
    for index in range(len(words)):
        for end in range(index, min(index + 6, len(words))):
            prefix = "".join(words[index:end])
            signatures.update((prefix + words[end], prefix + _singular(words[end])))
    return signatures


def _report_sentences(text: str) -> list[str]:
    return [
        sentence
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text)
        if not _NON_REPORT.search(sentence)
    ]


def may_need_classification(text: str) -> bool:
    return any(
        not sentence.rstrip().endswith("?")
        and len(sentence.split()) >= 4
        and not _ACKNOWLEDGEMENT.fullmatch(sentence.strip().rstrip(".!"))
        for sentence in _report_sentences(text)
    )


def _contains_fragment(text: str, fragment: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(fragment.casefold())}(?!\w)", text))


def ground_assignment(
    proposal: AssignmentProposal, text: str, known_keys: frozenset[str]
) -> dict[str, str | bool] | None:
    subject = _fold(proposal.subject).strip()
    subject = " ".join(subject.split())
    if not _SUBJECT.fullmatch(subject):
        return None
    subject_key = subject.replace(" ", "-")
    prefix, separator, last_word = subject_key.rpartition("-")
    key = f"work:{proposal.intent}:{prefix}{separator}{_singular(last_word)}"
    if not is_coordination_key(key):
        return None

    excerpt = proposal.source_excerpt.strip()
    subject_excerpt = proposal.subject_excerpt.strip()
    issue_excerpt = proposal.issue_excerpt.strip()
    normalized = excerpt.casefold()
    if (
        not subject_excerpt
        or not issue_excerpt
        or _subject_signature(subject_excerpt) != _subject_signature(subject)
        or issue_excerpt.casefold() in subject_excerpt.casefold()
        or not _contains_fragment(normalized, subject_excerpt)
        or not _contains_fragment(normalized, issue_excerpt)
        or normalized not in text.casefold()
    ):
        return None
    # Check the full sentence so a quoted fragment cannot omit a conditional lead-in.
    if not any(normalized in sentence.casefold() for sentence in _report_sentences(text)):
        return None

    matches = set(proposal.matching_keys)
    if len(matches) > 1 or matches - known_keys or (matches and matches != {key}):
        return None
    if key in known_keys and key not in matches:
        return None
    return {
        "work_type": key,
        "subject": subject,
        "intent": proposal.intent,
        "source_excerpt": excerpt,
        "matched": bool(matches),
    }
