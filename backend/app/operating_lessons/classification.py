"""Recognize lock reports with explicit evidence about the door's location."""

import re

from app.operating_lessons.routing import EXTERIOR_LOCK, INTERIOR_LOCK, UNKNOWN_LOCK

LOCK = re.compile(
    r"\b(?:lock(?:s|ed|ing)?|unlock(?:s|ed|ing)?|latch(?:es)?|deadbolt|bolt|strike plate|"
    r"schloss|schlösser|riegel|verriegelt|entriegel\w*|abschlie[ßs]\w*)\b",
    re.I,
)
PROBLEM = re.compile(
    r"\b(?:not|never|stuck|jammed|broken|defect\w*|slip\w*|loose|fail\w*|"
    r"can[’']t|cannot|won[’']t|doesn[’']t|wouldn[’']t|"
    r"klemmt|kaputt|nicht|geht nicht|blockiert)\b",
    re.I,
)
EXTERIOR = re.compile(
    r"\b(?:entrance|exterior|outside|building|communal|shared|front door|"
    r"main door|lobby|gate|garage|balcony|terrace|haustür|eingang\w*|"
    r"au[ßs]entür|balkon\w*|terrassen\w*)\b",
    re.I,
)
INTERIOR = re.compile(
    r"\b(?:bathroom|toilet door|bedroom|interior|inside door|"
    r"badezimmer\w*|badtür|schlafzimmer\w*|innentür\w*|zimmertür\w*)\b",
    re.I,
)


NON_DOOR = re.compile(
    r"\b(?:window|cabinet|cupboard|drawer|suitcase|locker|fenster|schrank)\b", re.I
)
DOOR = re.compile(r"\b(?:door|deadbolt|tür\w*|badtür|innentür\w*|zimmertür\w*)\b", re.I)


def explicit_interior_door(text: str) -> bool:
    return bool(
        INTERIOR.search(text)
        and DOOR.search(text)
        and not EXTERIOR.search(text)
        and not NON_DOOR.search(text)
    )


def lock_work_type(text: str) -> str | None:
    if not LOCK.search(text) or not PROBLEM.search(text) or NON_DOOR.search(text):
        return None
    if EXTERIOR.search(text):
        return EXTERIOR_LOCK
    if explicit_interior_door(text):
        return INTERIOR_LOCK
    if re.search(r"\b(?:door|latch|deadbolt|tür\w*|riegel|schloss)\b", text, re.I):
        return UNKNOWN_LOCK
    return None
