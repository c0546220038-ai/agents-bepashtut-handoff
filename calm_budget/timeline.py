"""Price along a timeline: what a recurring purchase really costs per month.

For each purchase after the first (per item), the engine looks at the gap in
days since the previous purchase and turns it into a monthly average:

    monthly average = amount / days between purchases x days per month

If the supply lasted longer (for example, less was used), the gap grows and the
monthly average goes down, which is exactly what the person wants to see.

Two choices are parameters until the person confirms them (see docs):
- basis: "previous" divides the PREVIOUS purchase's amount by the gap (the gap
  is how long that purchase lasted). "new" divides the new purchase's amount.
  When the price stays the same, both give the same result.
- days_per_month: a fixed month length, not the calendar month's days.
  Default 30, so a purchase that lasted exactly 30 days shows its own price
  (300 over 30 days = 300 a month) and anyone can check it by hand.
  30.4375 (365.25 / 12) is the precise alternative.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Iterable, Literal

from .money import Agorot, round_fraction

DEFAULT_DAYS_PER_MONTH = Decimal(30)


@dataclass(frozen=True)
class Purchase:
    date: dt.date
    amount: Agorot
    item: str = ""


@dataclass(frozen=True)
class TimelinePoint:
    item: str
    date: dt.date  # date of the purchase that closes the interval
    days: int
    monthly_average: Agorot
    change_from_previous: Agorot | None  # None for the first interval of an item


def _merge_same_day(purchases: Iterable[Purchase]) -> dict[str, list[Purchase]]:
    by_item: dict[str, dict[dt.date, Agorot]] = defaultdict(lambda: defaultdict(int))
    for p in purchases:
        by_item[p.item][p.date] += p.amount
    return {
        item: [Purchase(d, a, item) for d, a in sorted(days.items())]
        for item, days in by_item.items()
    }


def monthly_timeline(
    purchases: Iterable[Purchase],
    basis: Literal["previous", "new"] = "previous",
    days_per_month: Decimal = DEFAULT_DAYS_PER_MONTH,
) -> list[TimelinePoint]:
    dpm = Fraction(days_per_month)
    points: list[TimelinePoint] = []
    for item, seq in _merge_same_day(purchases).items():
        last_avg: Agorot | None = None
        for prev, new in zip(seq, seq[1:]):
            days = (new.date - prev.date).days
            amount = prev.amount if basis == "previous" else new.amount
            avg = round_fraction(Fraction(amount, days) * dpm)
            change = None if last_avg is None else avg - last_avg
            points.append(TimelinePoint(item, new.date, days, avg, change))
            last_avg = avg
    return sorted(points, key=lambda p: (p.date, p.item))
