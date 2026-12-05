"""Fixed message templates for the recurring messages.

Recurring messages (Sunday snapshot, fund reply, timeline price) come from
templates, not free text: the same shape every time is part of what makes them
calm. Every template returns (text, allowed numbers) and passes the Guard.

The wording here is a DRAFT for the person to approve or change.
"""

from __future__ import annotations

from .food import FoodStatus
from .guard import Guard, allowed_numbers
from .money import Agorot, fmt
from .timeline import TimelinePoint

_GUARD = Guard()


def _week_label(s: FoodStatus) -> tuple[str, list[int]]:
    w = s.week
    if w.start == w.end:
        return f"{w.start.day}/{w.start.month}", [w.start.day, w.start.month]
    return (
        f"{w.start.day}–{w.end.day}/{w.end.month}",
        [w.start.day, w.end.day, w.end.month],
    )


def sunday_food_snapshot(s: FoodStatus, monthly: Agorot) -> str:
    label, date_parts = _week_label(s)
    amounts = [s.available_this_week, s.left_month, s.spent_this_week, monthly]
    others: list[int] = [*date_parts, s.week.days, s.week.end.month, s.week.end.year]
    if s.available_this_week > 0:
        lines = [
            f"אפשר להוציא השבוע על אוכל ובית: {fmt(s.available_this_week)}",
            f"השבוע: {label}, {s.week.days} ימים.",
        ]
        if s.spent_this_week > 0:
            lines.append(f"יצא כבר השבוע: {fmt(s.spent_this_week)}.")
        lines.append(f"עד סוף החודש נשארו לאוכל ובית {fmt(s.left_month)}.")
    elif s.left_month > 0:
        lines = [
            f"עד סוף החודש נשארו לאוכל ובית: {fmt(s.left_month)}",
            f"השבוע: {label}, {s.week.days} ימים.",
        ]
    else:
        nxt_month = s.week.end.month % 12 + 1
        others += [1, nxt_month]
        lines = [
            f"תקציב האוכל והבית של {s.week.end.month} נוצל.",
            f"ב-1/{nxt_month} מתחיל חודש חדש עם {fmt(monthly)}.",
        ]
    lines.append("החישוב שלי.")
    text = "\n".join(lines)
    _GUARD.check(text, allowed_numbers(amounts, others))
    return text


def fund_reply(balance: Agorot, fund_name: str = "בקרן") -> str:
    """After "משכתי X": only how much is in the fund now."""
    text = f"{fund_name} יש עכשיו {fmt(balance)}. החישוב שלי."
    _GUARD.check(text, allowed_numbers([balance]))
    return text


def timeline_reply(p: TimelinePoint) -> str:
    """Only the monthly average and the difference from the previous one."""
    head = f"מחיר חודשי ממוצע: {fmt(p.monthly_average)}."
    amounts = [p.monthly_average]
    if p.change_from_previous is None:
        tail = ""
    elif p.change_from_previous < 0:
        tail = f" פחות ב-{fmt(-p.change_from_previous)} מהקודם."
        amounts.append(p.change_from_previous)
    elif p.change_from_previous > 0:
        tail = f" יותר ב-{fmt(p.change_from_previous)} מהקודם."
        amounts.append(p.change_from_previous)
    else:
        tail = " כמו הקודם."
    text = f"{head}{tail} החישוב שלי."
    _GUARD.check(text, allowed_numbers(amounts))
    return text
