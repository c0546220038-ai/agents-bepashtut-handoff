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
import unicodedata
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

# Iron rule: no opinions on health. The agent never comments on medication,
# dose, doctors, safety, or whether something is good or bad. Medication names
# are labels on a budget line, nothing more. These phrases never leave the agent,
# whoever asked and however the question was worded.
NO_OPINION = (
    "רופא",
    "רפואי",
    "התייעץ",
    "התייעצות",
    "ייעוץ",
    "מסוכן",
    "בריא",  # also catches לא בריא / בריאותך / בריאות שלך
    "תופעות לוואי",
    "מינון",
    "קו חם",
    "עזרה מקצועית",
    "איש מקצוע",
    "אנשי מקצוע",
    "גורם מקצועי",
    "זה טוב",
    "זה לא טוב",
    "לא טוב",
    "חשוב לציין",
    "מודאג",
    "דואג לך",
    "doctor",
    "consult",
    "dangerous",
    "side effect",
    "dosage",
    "medical",
)

# Merchant names that legitimately contain a blocked word (an itemised list
# may name them). They are removed before the check, nothing else is.
NO_OPINION_EXEMPT = ("שירותי בריאות",)


def visible(text: str) -> str:
    """NFKC, without invisible format characters (zero-width, bidi controls), so a
    blocked word cannot hide behind one."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", text) if unicodedata.category(ch) != "Cf")


MIN_QUOTED = 3  # shorter quoted strings are ignored: "" would split every word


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
    no_opinion: tuple[str, ...] = NO_OPINION
    marker: str = "החישוב שלי"
    min_hebrew_share: float = 0.7
    max_questions: int = 1
    extra_banned: list[str] = field(default_factory=list)

    def problems(self, text: str, allowed: set[str], quoted: Iterable[str] = ()) -> list[str]:
        """`quoted` are strings taken verbatim from the data (merchant names in an
        itemised list). Word rules check only the agent's own words around them."""
        found: list[str] = []
        if len(text) > self.max_chars:
            found.append(f"too long: {len(text)} > {self.max_chars}")
        if visible(text) != text:
            found.append("invisible or non-normal characters")
        text = visible(text)
        folded = text.casefold()
        names = {visible(q).casefold().strip() for q in quoted}
        for q in sorted((q for q in names if len(q) >= MIN_QUOTED), key=len, reverse=True):
            folded = folded.replace(q, " ")
        for word in (*self.banned, *self.extra_banned):
            if word.casefold() in folded:
                found.append(f"banned word: {word}")
        scrubbed = folded
        for name in NO_OPINION_EXEMPT:
            scrubbed = scrubbed.replace(name, "")
        for word in self.no_opinion:
            if word.casefold() in scrubbed:
                found.append(f"iron rule (no health opinions): {word}")
        if "!" in text:
            found.append("exclamation mark")
        if folded.count("?") > self.max_questions:
            found.append(f"more than {self.max_questions} question")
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

    def check(self, text: str, allowed: set[str], quoted: Iterable[str] = ()) -> None:
        issues = self.problems(text, allowed, quoted)
        if issues:
            raise ValueError("message blocked: " + "; ".join(issues))
