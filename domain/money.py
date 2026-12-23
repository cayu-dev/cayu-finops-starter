"""Money, in `Decimal`. Every figure the agent shows is computed in `domain/`, never by the model."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
# The mean Gregorian month, so a daily or hourly rate means the same in February and March.
DAYS_PER_MONTH = Decimal("365.2425") / 12
HOURS_PER_MONTH = DAYS_PER_MONTH * 24
# A Savings Plan's term is counted in years of 365 days.
HOURS_PER_TERM_YEAR = 365 * 24


def money(value: Decimal) -> str:
    """Rounded once, here, for a person: `$1,234.50`."""

    rounded = value.quantize(CENT, rounding=ROUND_HALF_UP)
    return f"-${-rounded:,}" if rounded < 0 else f"${rounded:,}"


def mean(values: Iterable[Decimal]) -> Decimal:
    found = list(values)
    return sum(found, Decimal(0)) / len(found)


def per_month(daily: Decimal) -> Decimal:
    return daily * DAYS_PER_MONTH
