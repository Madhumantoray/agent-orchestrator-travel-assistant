"""Naive rule-based natural language extraction (no LLM, by design)."""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Optional

MONTHS = {n.lower(): i for i, n in enumerate(calendar.month_name) if n}
MONTHS.update({n.lower(): i for i, n in enumerate(calendar.month_abbr) if n})
MONTHS["sept"] = 9
WEEKDAYS = {n.lower(): i for i, n in enumerate(calendar.day_name)}

TYPE_WORDS = {
    "flight": {"flight", "flights", "fly", "plane"},
    "hotel": {"hotel", "hotels", "stay", "room", "accommodation"},
    "train": {"train", "trains", "rail"},
}

_STOP = {
    "for", "on", "from", "next", "this", "tomorrow", "today", "with", "by", "at",
    "and", "please", "under", "in", "around", "via", "leaving", "departing",
    "returning", "after", "before", "to", "the", "of", "weekend",
} | set(MONTHS) | set(WEEKDAYS)
# Words that follow "to" in "I want to travel ..." and are not places.
_NOT_A_PLACE = {
    "travel", "go", "fly", "book", "get", "see", "visit", "stay", "be", "take",
    "plan", "make", "find", "a", "an", "the", "me", "us", "my", "some", "something",
}

_MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))


def parse_type(text: str) -> Optional[str]:
    words = set(re.findall(r"[a-z]+", text.lower()))
    for kind, vocab in TYPE_WORDS.items():
        if words & vocab:
            return kind
    return None


def _format_place_word(word: str) -> str:
    if word.isupper() and len(word) <= 3:
        return word
    if word.islower() or word.isupper():
        return word.capitalize()
    return word[0].upper() + word[1:]


def _strip_sentence_dot(word: str) -> str:
    if word.endswith(".") and not re.fullmatch(r"(?:[A-Za-z]\.){2,}|[A-Za-z]{1,2}\.", word):
        return word[:-1]
    return word


def _place_after(text: str, keywords: set[str]) -> Optional[str]:
    tokens = re.findall(r"[A-Za-z][\w'.-]*|\d+", text)
    for i, tok in enumerate(tokens):
        if tok.lower() not in keywords:
            continue
        place: list[str] = []
        for nxt in tokens[i + 1:]:
            clean = nxt.rstrip(".")
            if clean.lower() in _STOP or nxt.isdigit():
                break
            place.append(_strip_sentence_dot(nxt))
        if place and place[0].lower() not in _NOT_A_PLACE:
            return " ".join(_format_place_word(w) for w in place)
    return None


def parse_destination(text: str) -> Optional[str]:
    return _place_after(text, {"to", "in", "at", "visit"})


def parse_origin(text: str) -> Optional[str]:
    return _place_after(text, {"from"})


def _roll_forward(month: int, day: int, today: date) -> Optional[date]:
    max_ahead = 8 if (month, day) == (2, 29) else 1
    for offset in range(max_ahead + 1):
        year = today.year + offset
        if _valid(year, month, day):
            d = date(year, month, day)
            if d >= today:
                return d
    return None


def _valid(y: int, m: int, d: int) -> bool:
    try:
        date(y, m, d)
        return True
    except ValueError:
        return False


def find_vague_date(text: str) -> Optional[str]:
    m = re.search(r"\b(?:next|this)\s+(?:month|week|weekend|year)\b", text.lower())
    return m.group(0) if m else None


def parse_date(text: str, today: date) -> tuple[Optional[date], bool]:
    """Return (date, is_vague). A vague answer ("next month") has no usable date."""
    t = text.lower()
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t)
    if m and _valid(*map(int, m.groups())):
        return date(*map(int, m.groups())), False
    if re.search(r"\btoday\b", t):
        return today, False
    if re.search(r"\btomorrow\b", t):
        return today + timedelta(days=1), False
    m = re.search(rf"\b({_MONTH_RE})\b\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", t)
    if m:
        return _roll_forward(MONTHS[m.group(1)], int(m.group(2)), today), False
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH_RE})\b", t)
    if m:
        return _roll_forward(MONTHS[m.group(2)], int(m.group(1)), today), False
    m = re.search(r"\b(?:next\s+|this\s+|on\s+)?(" + "|".join(WEEKDAYS) + r")\b", t)
    if m:
        ahead = (WEEKDAYS[m.group(1)] - today.weekday()) % 7 or 7
        return today + timedelta(days=ahead), False
    if find_vague_date(t):
        return None, True
    return None, False
