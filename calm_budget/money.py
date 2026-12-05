"""Exact money handling.

Every amount inside the engine is an integer number of agorot (1 ₪ = 100 agorot).
No floats ever touch an amount, so "every number checked twice" is a property
of the code, not a hope about the model.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction

Agorot = int


def to_agorot(value: str | int | Decimal) -> Agorot:
    """Parse a shekel amount ("1,200", "2345.67", 15) into agorot.

    Floats are rejected on purpose: 0.1 + 0.2 is not 0.3.
    More than two decimal places is rejected rather than silently rounded.
    """
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError("amounts must be str, int or Decimal, never float")
    if isinstance(value, int):
        return value * 100
    if isinstance(value, str):
        cleaned = value.replace("₪", "").replace(",", "").replace(" ", "").strip()
        try:
            value = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"not an amount: {value!r}") from exc
    scaled = value * 100
    if scaled != scaled.to_integral_value():
        raise ValueError(f"more than two decimal places: {value}")
    return int(scaled)


def round_fraction(value: Fraction) -> Agorot:
    """Round an exact fraction of agorot to the nearest agora, halves away from zero."""
    d = Decimal(value.numerator) / Decimal(value.denominator)
    return int(d.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def fmt(agorot: Agorot, symbol: bool = True) -> str:
    """Format agorot the way the agent writes them: 1,200 ₪ / 38.71 ₪ / 2,345.67 ₪.

    Whole shekels are written without decimals. A negative amount keeps its sign
    here; wording around it (calm, no alarm) is the message layer's job.
    """
    sign = "-" if agorot < 0 else ""
    a = abs(agorot)
    shekels, rest = divmod(a, 100)
    text = f"{shekels:,}" if rest == 0 else f"{shekels:,}.{rest:02d}"
    return f"{sign}{text} ₪" if symbol else f"{sign}{text}"
