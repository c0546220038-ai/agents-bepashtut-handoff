"""Fixed message templates for the recurring messages.

Recurring messages (Sunday snapshot, fund reply, timeline price) come from
templates, not free text: the same shape every time is part of what makes them
calm. Every template returns (text, allowed numbers) and passes the Guard.

The wording here is a DRAFT for the person to approve or change.
"""

from __future__ import annotations

import datetime as dt

from .food import FoodStatus, Week
from .guard import Guard, allowed_numbers
from .money import Agorot, fmt
from .timeline import TimelinePoint

_GUARD = Guard()


def week_label(w: Week) -> tuple[str, list[int]]:
    if w.start == w.end:
        return f"{w.start.day}/{w.start.month}", [w.start.day, w.start.month]
    # Two whole dates joined by Hebrew words: a range such as "6–12/12" shows
    # reversed on a right-to-left screen.
    return (
        f"מ-{w.start.day}/{w.start.month} עד {w.end.day}/{w.end.month}",
        [w.start.day, w.start.month, w.end.day, w.end.month],
    )


def sunday_food_snapshot(s: FoodStatus, monthly: Agorot) -> str:
    label, date_parts = week_label(s.week)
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


def month_opening(
    year: int,
    month: int,
    variable: Agorot,
    food_monthly: Agorot,
    food_daily: Agorot,
    first_week_label: str,
    first_week_parts: list[int],
    first_week: Agorot,
    fund_name: str,
    fund_balance: Agorot,
) -> str:
    """1st of the month: one number on top (what can be spent), then the frame."""
    text = "\n".join(
        [
            f"אפשר להוציא החודש על משתנות: {fmt(variable)}",
            f"חודש {month} נפתח.",
            f"אוכל ובית: {fmt(food_monthly)} לחודש, {fmt(food_daily)} ליום.",
            f"שבוע ראשון ({first_week_label}): {fmt(first_week)}.",
            f"{fund_name} יש עכשיו {fmt(fund_balance)}.",
            "החישוב שלי.",
        ]
    )
    _GUARD.check(
        text,
        allowed_numbers(
            [variable, food_monthly, food_daily, first_week, fund_balance],
            [month, year, *first_week_parts],
        ),
    )
    return text


def freshness_line(data_until: dt.date | None, today: dt.date) -> str:
    """A calm line when bank data is missing or more than a day old; else empty."""
    if data_until is None:
        return "עוד אין נתונים מהבנק, אז זה לפי התוכנית בלבד."
    if (today - data_until).days > 1:
        return f"הנתונים עד {data_until.day}/{data_until.month}."
    return ""


CONNECTION_LINES = {
    # The bank fetch paused itself after a login error, so the account is never
    # locked. It resumes after the password secret is updated and one manual run.
    "login": "החיבור לבנק מושהה, כדי שהחשבון לא יינעל. אחרי עדכון הסיסמה במאגר הבנק והפעלה אחת, הוא ימשיך.",
    # The bank repository's secrets hold no complete set of login details yet.
    "setup": "החיבור לבנק מחכה לפרטי הכניסה במאגר הבנק.",
}


def connection_line(result: str | None) -> str:
    """One calm line about the bank connection, or empty when there is nothing to say."""
    line = CONNECTION_LINES.get(result or "", "")
    if line:
        _GUARD.check(line, set())
    return line


def plan_only_snapshot(week: Week) -> str:
    """Sunday message before any bank data exists: the plan, said plainly."""
    label, parts = week_label(week)
    text = "\n".join([
        f"התקציב לאוכל ובית לשבוע הזה: {fmt(week.planned)}",
        f"השבוע: {label}, {week.days} ימים.",
        "עוד אין נתונים מהבנק, אז זה לפי התוכנית בלבד.",
        "החישוב שלי.",
    ])
    _GUARD.check(text, allowed_numbers([week.planned], [*parts, week.days]))
    return text
