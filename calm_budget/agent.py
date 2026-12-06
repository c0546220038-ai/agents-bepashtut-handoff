"""The agent's working state, read from three private folders:

    config/budget.json   the plan and the fund (from the private sheet)
    data/transactions.json   merged bank and card transactions (from moneyman)
    state/               the fund's withdrawals and the learned rules

`status()` is the only source of numbers for the language model: it may quote
these strings and nothing else (`check` enforces that on free-form replies).
"""

from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from . import store
from .budget import BudgetPlan, variable_left
from .categorize import Categorizer, Category, one_question, totals, txn_ref
from .food import daily_amount, food_status, week_for, weekly_plan
from .fund import Fund, Withdrawal
from .messages import (
    connection_line, freshness_line, fund_reply, month_opening, plan_only_snapshot, sunday_food_snapshot, timeline_reply, week_label,
)
from .money import fmt, to_agorot
from .timeline import Purchase, monthly_timeline


@dataclass
class Paths:
    root: Path

    @property
    def config(self) -> Path:
        return self.root / "config" / "budget.json"

    @property
    def data(self) -> Path:
        return self.root / "data" / "transactions.json"

    @property
    def fund(self) -> Path:
        return self.root / "state" / "fund.json"

    @property
    def rules(self) -> Path:
        return self.root / "state" / "rules.json"

    @property
    def scrape(self) -> Path:
        return self.root / "state" / "scrape.json"


def _read(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


class Agent:
    def __init__(self, root: Path):
        self.p = Paths(root)
        cfg = _read(self.p.config, None)
        if cfg is None:
            raise FileNotFoundError(f"missing {self.p.config}")
        pl = cfg["plan"]
        self.plan = BudgetPlan(*(to_agorot(pl[k]) for k in ("income", "fixed", "food_home", "savings", "variable")))
        f = cfg["fund"]
        y, m = (int(x) for x in f["start"].split("-"))
        self.fund_name = f.get("name", "בקרן")
        self.fund = Fund(to_agorot(f["monthly_deposit"]), y, m)
        for w in _read(self.p.fund, {"withdrawals": []})["withdrawals"]:
            self.fund.withdrawals.append(Withdrawal(dt.date.fromisoformat(w["date"]), int(w["amount"]), w.get("item", "")))
        tl = cfg.get("timeline", {})
        self.tl_basis = tl.get("basis", "previous")
        self.tl_days = Decimal(str(tl.get("days_per_month", "30")))
        self.cat = Categorizer()
        for r in reversed(_read(self.p.rules, [])):
            self.cat.learn(r["pattern"], Category(r["category"]), r.get("source"))
        self.records = store.load(self.p.data)
        self.connection = _read(self.p.scrape, {}).get("result")

    # ---------- reading ----------

    def _month_items(self, today: dt.date):
        txns = [t for t in store.to_transactions(self.records)
                if t.date.year == today.year and t.date.month == today.month and t.date <= today]
        return [self.cat.categorize(t) for t in txns]

    def _data_until(self) -> dt.date | None:
        stamp = store.latest_scrape(self.records)
        return dt.date.fromisoformat(stamp[:10]) if stamp else None

    def status(self, today: dt.date) -> dict:
        items = self._month_items(today)
        food = food_status(
            self.plan.food_home, today,
            [(c.txn.date, c.txn.amount) for c in items if c.category is Category.FOOD_HOME],
        )
        sums = totals(items)
        unknown = [c for c in items if c.category is Category.VARIABLE and not c.confident and c.txn.amount > 0]
        # Rule: a missing fact is asked, never guessed. Unknown merchants could be
        # fixed expenses, so the variable number waits until they are answered.
        var_left = None if unknown else variable_left(self.plan, sums[Category.VARIABLE])
        q = one_question(items)
        label, _ = week_label(food.week)
        until = self._data_until()
        n = fmt  # strings the model may quote, exactly as written
        return {
            "today": today.isoformat(),
            "connection": self.connection,
            "data_until": until.isoformat() if until else None,
            "food": {
                "monthly": n(self.plan.food_home, False),
                "daily": n(daily_amount(self.plan.food_home, today.year, today.month), False),
                "week": label,
                "week_days": food.week.days,
                "available_this_week": n(food.available_this_week, False),
                "spent_this_week": n(food.spent_this_week, False),
                "left_this_week": n(food.left_this_week, False),
                "spent_month": n(food.spent_month, False),
                "left_month": n(food.left_month, False),
            },
            "variable": {
                "monthly": n(self.plan.variable, False),
                "spent": n(sums[Category.VARIABLE], False),
                "left": n(var_left, False) if var_left is not None else None,
                "unknown_merchants": len(unknown),
            },
            "health_fund_spent": n(sums[Category.HEALTH_FUND], False),
            "fund": {"name": self.fund_name, "balance": n(self.fund.balance(today), False)},
            "question": None if q is None else {
                "ref": txn_ref(q.txn), "date": q.txn.date.isoformat(), "description": q.txn.description,
                "amount": n(q.txn.amount, False),
            },
        }

    # ---------- scheduled messages ----------

    def _with_lines(self, text: str, *lines: str) -> str:
        return "\n".join([text, *(x for x in lines if x)])

    def sunday_snapshot(self, today: dt.date) -> str:
        conn = connection_line(self.connection)
        if not self.records:
            week = week_for(weekly_plan(self.plan.food_home, today.year, today.month), today)
            return self._with_lines(plan_only_snapshot(week), conn)
        items = self._month_items(today)
        food = food_status(
            self.plan.food_home, today,
            [(c.txn.date, c.txn.amount) for c in items if c.category is Category.FOOD_HOME],
        )
        text = sunday_food_snapshot(food, self.plan.food_home)
        return self._with_lines(text, freshness_line(self._data_until(), today), conn)

    def month_open(self, today: dt.date) -> str:
        first = weekly_plan(self.plan.food_home, today.year, today.month)[0]
        label, parts = week_label(first)
        text = month_opening(
            today.year, today.month, self.plan.variable, self.plan.food_home,
            daily_amount(self.plan.food_home, today.year, today.month),
            label, parts, first.planned, self.fund_name, self.fund.balance(today),
        )
        return self._with_lines(text, connection_line(self.connection))

    # ---------- things the person tells the agent ----------

    def withdraw(self, amount: str, today: dt.date, item: str = "") -> str:
        agorot = to_agorot(amount)
        self.fund.withdraw(today, agorot, item)
        _write(self.p.fund, {"withdrawals": [
            {"date": w.date.isoformat(), "amount": w.amount, "item": w.item} for w in self.fund.withdrawals
        ]})
        lines = [fund_reply(self.fund.balance(today), self.fund_name)]
        pts = [p for p in monthly_timeline(
            [Purchase(w.date, w.amount, w.item) for w in self.fund.withdrawals],
            basis=self.tl_basis, days_per_month=self.tl_days,
        ) if p.item == item and p.date == today]
        if pts:
            lines.append(timeline_reply(pts[-1]))
        return "\n".join(lines)

    def description_of(self, ref: str) -> str:
        """The merchant name behind a reference from status.question or the app."""
        if not REF.fullmatch(ref or ""):
            raise ValueError("bad reference")
        for t in store.to_transactions(self.records):
            if txn_ref(t) == ref:
                return t.description
        raise ValueError("no transaction with this reference")

    def learn(self, pattern: str, category: str, source: str | None = None) -> str:
        pattern = clean_pattern(pattern)
        cat = Category(category)
        if cat not in LEARNABLE:
            raise ValueError(f"cannot learn category {category}")
        if source not in (None, "discount", "max"):
            raise ValueError("source must be discount or max")
        rules = _read(self.p.rules, [])
        rules.insert(0, {"pattern": pattern, "category": cat.value, "source": source})
        _write(self.p.rules, rules)
        return f"נשמר: {pattern} = {LEARNABLE[cat]}"

    def learn_ref(self, ref: str, category: str, source: str | None = None) -> str:
        return self.learn(self.description_of(ref), category, source)


# What a person can teach. Income and the card bill are recognised by the engine only.
LEARNABLE = {
    Category.FOOD_HOME: "אוכל ובית", Category.FIXED: "קבועות", Category.HEALTH_FUND: "קופת חולים",
    Category.VARIABLE: "משתנות", Category.SAVINGS: "חיסכון",
}
REF = re.compile(r"[0-9a-f]{12}")


def clean_pattern(pattern: str) -> str:
    """A learned pattern is a plain label: no control or invisible characters, 2 to 80 long."""
    text = "".join(ch for ch in unicodedata.normalize("NFKC", pattern) if not unicodedata.category(ch).startswith("C"))
    text = " ".join(text.split())
    if not 2 <= len(text) <= 80:
        raise ValueError("pattern must be 2 to 80 characters")
    return text


def allowed_from_status(status: dict) -> set[str]:
    """Every number token the engine produced in a status, for checking free-form
    replies. Merchant names and references are data, not engine numbers: skipped."""
    from .guard import NUMBER, _norm

    out: set[str] = set()

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k not in ("description", "ref"):
                    walk(x)
        elif isinstance(v, (str, int)) and not isinstance(v, bool):
            for t in NUMBER.findall(str(v)):
                t = _norm(t)
                out.add(t)
                if t.isdigit():
                    out.add(str(int(t)))  # "06" in a date is written "6"

    walk(status)
    return out

