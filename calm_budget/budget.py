"""The fixed budget structure (order never changes):

    א. income  ב. fixed (incl. accumulating funds)  ג. food & home
    ד. savings (its own line)  ה. variable = what is left, one number a month

The plan refuses to exist if the lines do not add up exactly, so a wrong
number in the sheet is caught before any message is written.
"""

from __future__ import annotations

from dataclasses import dataclass

from .money import Agorot


class PlanMismatch(ValueError):
    pass


@dataclass(frozen=True)
class BudgetPlan:
    income: Agorot
    fixed: Agorot
    food_home: Agorot
    savings: Agorot
    variable: Agorot

    def __post_init__(self) -> None:
        expected = self.income - self.fixed - self.food_home - self.savings
        if expected != self.variable:
            raise PlanMismatch(
                f"variable should be {expected} agorot, the sheet says {self.variable}"
            )

    @classmethod
    def from_lines(cls, income: Agorot, fixed: Agorot, food_home: Agorot, savings: Agorot) -> "BudgetPlan":
        return cls(income, fixed, food_home, savings, income - fixed - food_home - savings)


def variable_left(plan: BudgetPlan, spent_variable_this_month: Agorot) -> Agorot:
    """The single monthly number: how much of the variable line is still free."""
    return plan.variable - spent_variable_this_month
