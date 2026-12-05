"""The last check before any message is sent (rules 6, 7 and 11).

Questions the guard answers mechanically:
- short?            under the length limit
- calm?             no alarm words, no exclamation marks, never "בערך"
- in Hebrew?        most letters are Hebrew
- in shekels?       any amount carries ₪, and calculations say "החישוב שלי"
- numbers from data? every number in the text was produced by the engine

A message that fails is not sent; it goes back to be rewritten.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from .money import Agorot, fmt

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
HEBREW = re.compile(r"[֐-׿]")
LATIN = re.compile(r"[A-Za-z]")

DEFAULT_BANNED = (
    "בערך",
    "אזהרה",
    "חריגה",
    "חרגת",
    "שימו לב",
    "שים לב",
    "דחוף",
    "מינוס",
    "בעיה",
    "סכנה",
)


def _norm(token: str) -> str:
    return token.replace(",", "")


def allowed_numbers(amounts: Iterable[Agorot] = (), others: Iterable[int | str] = ()) -> set[str]:
    """The set of number tokens a message may contain."""
    out = {_norm(fmt(abs(a), symbol=False)) for a in amounts}
    out |= {_norm(str(o)) for o in others}
    return out


@dataclass
class Guard:
    max_chars: int = 600
    banned: tuple[str, ...] = DEFAULT_BANNED
    marker: str = "החישוב שלי"
    min_hebrew_share: float = 0.7
    extra_banned: list[str] = field(default_factory=list)

    def problems(self, text: str, allowed: set[str]) -> list[str]:
        found: list[str] = []
        if len(text) > self.max_chars:
            found.append(f"too long: {len(text)} > {self.max_chars}")
        for word in (*self.banned, *self.extra_banned):
            if word in text:
                found.append(f"banned word: {word}")
        if "!" in text:
            found.append("exclamation mark")
        heb, lat = len(HEBREW.findall(text)), len(LATIN.findall(text))
        if heb + lat and heb / (heb + lat) < self.min_hebrew_share:
            found.append("not mostly Hebrew")
        numbers = [_norm(n) for n in NUMBER.findall(text)]
        for n in numbers:
            if n not in allowed:
                found.append(f"number not from the engine: {n}")
        if any("." in n or len(n) >= 3 for n in numbers):
            if "₪" not in text:
                found.append("amount without ₪")
            if self.marker not in text:
                found.append(f'calculation without "{self.marker}"')
        return found

    def check(self, text: str, allowed: set[str]) -> None:
        issues = self.problems(text, allowed)
        if issues:
            raise ValueError("message blocked: " + "; ".join(issues))
