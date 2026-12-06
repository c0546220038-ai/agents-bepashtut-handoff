"""Sorting transactions into the budget's lines.

Key rules:
- The monthly Max bill that Discount pays in one lump is NOT an expense: the
  individual purchases already come from Max. Counting both would double every
  credit-card purchase. That line is marked CARD_BILL and left out of every sum.
- Every supermarket / grocery purchase is food & home, cleaning and toiletries
  included. No split.
- Purchases through a health fund (קופת חולים) are counted separately.
- When a line is unclear (a pharmacy can be medication or soap), the engine
  does not guess: it marks the transaction uncertain, and the agent asks ONE
  question. The answer becomes a permanent rule (learned rules beat defaults).
"""

from __future__ import annotations

import hashlib

import datetime as dt
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Iterable

from .money import Agorot


class Category(str, Enum):
    FOOD_HOME = "food_home"
    FIXED = "fixed"
    HEALTH_FUND = "health_fund"
    VARIABLE = "variable"
    SAVINGS = "savings"
    INCOME = "income"
    CARD_BILL = "card_bill"  # excluded from all sums (double counting)


@dataclass(frozen=True)
class Transaction:
    date: dt.date
    description: str
    amount: Agorot  # positive = money out, negative = money in / refund
    source: str  # "discount" | "max" | "manual"
    status: str = "completed"
    identifier: str | None = None
    installment: tuple[int, int] | None = None


@dataclass(frozen=True)
class Rule:
    pattern: str
    category: Category
    source: str | None = None  # restrict to one source, e.g. the card bill on "discount"
    confident: bool = True  # False = the agent should ask before trusting this

    def matches(self, t: Transaction) -> bool:
        if self.source and t.source != self.source:
            return False
        return self.pattern.casefold() in t.description.casefold()


# Generic public defaults. Personal merchants (rent, phone, ...) live in the
# local, git-ignored rules file, never in this public repository.
DEFAULT_RULES: tuple[Rule, ...] = (
    *(Rule(p, Category.CARD_BILL, "discount") for p in ("מקס איט", "max it", "לאומי קארד", "leumi card")),
    *(Rule(p, Category.HEALTH_FUND) for p in ("קופת חולים", "כללית", "מכבי", "מאוחדת", "לאומית")),
    # Ambiguous on purpose: could be medication or toiletries / a meal or groceries.
    # Listed BEFORE the generic grocery words, so "סופר-פארם" never matches "סופר".
    *(Rule(p, Category.FOOD_HOME, confident=False) for p in ("סופר-פארם", "סופר פארם", "super-pharm", "superpharm", "גוד פארם", "good pharm")),
    *(Rule(p, Category.FOOD_HOME, confident=False) for p in ("wolt", "וולט")),
    *(
        Rule(p, Category.FOOD_HOME)
        for p in (
            "שופרסל", "shufersal", "רמי לוי", "rami levy", "ויקטורי", "victory",
            "יוחננוף", "אושר עד", "osher ad", "טיב טעם", "יינות ביתן",
            "חצי חינם", "קרפור", "carrefour", "am:pm", "am pm", "פרש מרקט",
            "מכולת", "סופר", "מינימרקט",
        )
    ),
)


@dataclass(frozen=True)
class Categorized:
    txn: Transaction
    category: Category
    confident: bool
    rule: Rule | None


@dataclass
class Categorizer:
    learned: list[Rule] = field(default_factory=list)
    defaults: tuple[Rule, ...] = DEFAULT_RULES

    def learn(self, pattern: str, category: Category, source: str | None = None) -> Rule:
        """A correction from the person becomes a permanent rule, checked first."""
        rule = Rule(pattern.strip(), category, source, confident=True)
        self.learned.insert(0, rule)
        return rule

    def categorize(self, t: Transaction) -> Categorized:
        for rule in (*self.learned, *self.defaults):
            if rule.matches(t):
                return Categorized(t, rule.category, rule.confident, rule)
        if t.amount < 0 and t.source == "discount":
            return Categorized(t, Category.INCOME, True, None)
        return Categorized(t, Category.VARIABLE, False, None)


def totals(items: Iterable[Categorized]) -> dict[Category, Agorot]:
    out: dict[Category, Agorot] = {c: 0 for c in Category}
    for c in items:
        out[c.category] += c.txn.amount
    out[Category.CARD_BILL] = 0  # never counted
    return out


def txn_ref(t: Transaction) -> str:
    """A short, stable reference to one transaction. The agent and the app pass
    this, never the merchant's name, so a name can never become part of a command."""
    key = "|".join((t.date.isoformat(), t.source, str(t.amount), t.description, t.identifier or ""))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def one_question(items: Iterable[Categorized]) -> Categorized | None:
    """At most one question per message: the largest uncertain purchase."""
    unsure = [c for c in items if not c.confident and c.txn.amount > 0]
    return max(unsure, key=lambda c: (c.txn.amount, c.txn.date), default=None)


def _decimal_amount(value: float | int | str) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def from_scraper(txn: dict, source: str) -> Transaction:
    """Adapt one israeli-bank-scrapers transaction.

    The scraper reports money out as a negative chargedAmount. Inside the engine
    money out is positive. Check this sign on the first real data before trusting it.
    """
    charged = _decimal_amount(txn["chargedAmount"])
    inst = txn.get("installments")
    return Transaction(
        date=dt.date.fromisoformat(str(txn["date"])[:10]),
        description=str(txn.get("description", "")).strip(),
        amount=int(-charged * 100),
        source=source,
        status=str(txn.get("status", "completed")),
        identifier=str(txn["identifier"]) if txn.get("identifier") is not None else None,
        installment=(int(inst["number"]), int(inst["total"])) if inst else None,
    )
