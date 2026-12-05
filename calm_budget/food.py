"""Food & home budget: daily amount, Sunday–Saturday weeks, rollover inside the month.

Rules implemented (from the agent's instructions):
- daily amount = monthly food budget / days in the month
- a week runs Sunday to Saturday; a partial week at the start or end of the
  month gets only the days that fall inside the month
- weekly budget = daily amount x days of that week inside the month
- leftovers and overspend roll over inside the month (never across months)
- the weekly amount is a recommendation, not a cap

Rounding: the daily amount is rounded to the agora once, and every week is
exactly (that daily amount x its days), so anyone can check it by hand.
The few agorot that rounding leaves over (or takes) go into the LAST week of
the month, so the weeks always add up to the monthly budget exactly.
"""

from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass
from fractions import Fraction
from typing import Iterable

from .money import Agorot, round_fraction


@dataclass(frozen=True)
class Week:
    index: int  # 0-based inside the month
    start: dt.date
    end: dt.date  # inclusive
    days: int
    planned: Agorot


def days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def daily_amount(monthly: Agorot, year: int, month: int) -> Agorot:
    """Daily amount rounded to the agora, for display only (weeks use exact shares)."""
    return round_fraction(Fraction(monthly, days_in_month(year, month)))


def _week_ranges(year: int, month: int) -> list[tuple[dt.date, dt.date]]:
    first = dt.date(year, month, 1)
    last = dt.date(year, month, days_in_month(year, month))
    ranges = []
    start = first
    while start <= last:
        # Python: Monday=0 ... Sunday=6. Days until Saturday (5):
        days_to_saturday = (5 - start.weekday()) % 7
        end = min(start + dt.timedelta(days=days_to_saturday), last)
        ranges.append((start, end))
        start = end + dt.timedelta(days=1)
    return ranges


def weekly_plan(monthly: Agorot, year: int, month: int) -> list[Week]:
    """Split the monthly food budget into Sunday–Saturday weeks, exact to the agora."""
    daily = daily_amount(monthly, year, month)
    ranges = _week_ranges(year, month)
    days = [(e - s).days + 1 for s, e in ranges]
    planned = [daily * d for d in days]
    planned[-1] += monthly - sum(planned)  # rounding agorot, never more than a few
    return [Week(i, s, e, days[i], planned[i]) for i, (s, e) in enumerate(ranges)]


def rounding_adjustment(monthly: Agorot, year: int, month: int) -> Agorot:
    """Agorot added to (or taken from) the last week because of rounding."""
    return monthly - daily_amount(monthly, year, month) * days_in_month(year, month)


def week_for(plan: list[Week], day: dt.date) -> Week:
    for w in plan:
        if w.start <= day <= w.end:
            return w
    raise ValueError(f"{day} is not inside this month's plan")


@dataclass(frozen=True)
class FoodStatus:
    week: Week
    available_this_week: Agorot  # planned through this week minus spent before it
    spent_this_week: Agorot
    left_this_week: Agorot  # available_this_week - spent_this_week (may be < 0)
    spent_month: Agorot
    left_month: Agorot  # monthly budget - spent this month (may be < 0)
    planned_next_weeks: Agorot  # sum of the plan for the weeks after this one


def food_status(
    monthly: Agorot,
    today: dt.date,
    spending: Iterable[tuple[dt.date, Agorot]],
) -> FoodStatus:
    """Where the food budget stands on `today`, with rollover inside the month.

    `spending` is (purchase date, amount in agorot) for food & home purchases.
    Refunds are negative amounts. Purchases outside today's month are ignored.
    """
    plan = weekly_plan(monthly, today.year, today.month)
    week = week_for(plan, today)
    in_month = [(d, a) for d, a in spending if d.year == today.year and d.month == today.month]
    spent_before = sum(a for d, a in in_month if d < week.start)
    spent_this = sum(a for d, a in in_month if week.start <= d <= min(week.end, today))
    spent_month = sum(a for d, a in in_month if d <= today)
    planned_through = sum(w.planned for w in plan if w.index <= week.index)
    available = planned_through - spent_before
    return FoodStatus(
        week=week,
        available_this_week=available,
        spent_this_week=spent_this,
        left_this_week=available - spent_this,
        spent_month=spent_month,
        left_month=monthly - spent_month,
        planned_next_weeks=sum(w.planned for w in plan if w.index > week.index),
    )
