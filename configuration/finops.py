"""What you set for this agent. The constants are yours to edit. What the environment holds is only
which account and repository to use, the monthly budget and the keys (`.env.example`)."""

from __future__ import annotations

import os
from decimal import Decimal, InvalidOperation

# When the daily check runs: a cron expression, and the time zone it is in.
SCHEDULE = "0 7 * * *"
TIMEZONE = "UTC"
# What the page calls the account. Empty: its AWS account number.
ACCOUNT_NAME = ""


def _text(name: str) -> str | None:
    return os.environ.get(name, "").strip() or None


def scripts_are_allowed() -> bool:
    """The agent may read AWS with scripts of its own only through a role, which keeps them read-only."""

    return bool(_text("FINOPS_ROLE_ARN"))


def aws_is_configured() -> bool:
    """Naming a role or regions turns the real account on. With neither, the agent works on the
    made-up account in `sample/`."""

    return bool(_text("FINOPS_ROLE_ARN") or _text("FINOPS_REGIONS"))


def github_repository() -> str | None:
    """Where approved savings become issues. Unset: savings are only shown."""

    return _text("FINOPS_GITHUB_REPOSITORY")


def monthly_budget() -> Decimal | None:
    """The most the agent may spend on model calls in a calendar month. Unset: no limit."""

    text = _text("FINOPS_MONTHLY_BUDGET_USD")
    if text is None:
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        amount = Decimal(0)
    if not amount.is_finite() or amount <= 0:
        raise ValueError("FINOPS_MONTHLY_BUDGET_USD must be an amount in dollars, such as 100.")
    return amount
