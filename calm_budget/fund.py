"""Accumulating (sinking) fund: money set aside every month for a recurring need.

- A fixed monthly deposit is added on the 1st of every month, starting at the
  start month (inclusive).
- Every withdrawal the person reports ("משכתי X") is subtracted.
- The reply to a withdrawal is one thing only: how much is in the fund now.

The ledger is append-only: a mistaken entry is fixed with a correcting entry,
never by editing history, so the balance can always be re-derived.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from .money import Agorot


@dataclass(frozen=True)
class Withdrawal:
    date: dt.date
    amount: Agorot
    item: str = ""  # optional: which item, for the timeline price


@dataclass
class Fund:
    monthly_deposit: Agorot
    start_year: int
    start_month: int
    withdrawals: list[Withdrawal] = field(default_factory=list)

    def months_deposited(self, as_of: dt.date) -> int:
        months = (as_of.year - self.start_year) * 12 + (as_of.month - self.start_month) + 1
        return max(months, 0)

    def deposits(self, as_of: dt.date) -> Agorot:
        return self.months_deposited(as_of) * self.monthly_deposit

    def withdraw(self, date: dt.date, amount: Agorot, item: str = "") -> Agorot:
        """Record a withdrawal and return the balance right after it."""
        if amount <= 0:
            raise ValueError("a withdrawal is a positive amount")
        self.withdrawals.append(Withdrawal(date, amount, item))
        return self.balance(date)

    def balance(self, as_of: dt.date) -> Agorot:
        taken = sum(w.amount for w in self.withdrawals if w.date <= as_of)
        return self.deposits(as_of) - taken
