"""The day's report: what the web page shows, what the model explains and what an issue says."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from domain.account import Account
from domain.changes import Change, can_compare, daily_totals, find_changes, usual_month
from domain.money import money
from domain.savings import Saving, find_left_out, find_savings

# AWS's names on the bill that say little to anyone else. One that isn't here keeps AWS's name.
SERVICES = {
    "EC2 - Other": "Network gateways, disks and snapshots",
    "Amazon Elastic Compute Cloud - Compute": "Servers (EC2)",
    "Amazon Relational Database Service": "Databases (RDS)",
    "Amazon Simple Storage Service": "File storage (S3)",
    "Amazon Virtual Private Cloud": "Networks and IP addresses (VPC)",
}
ACRONYMS = {"Nat": "NAT", "Vpc": "VPC"}


def build_report(account: Account) -> dict[str, Any]:
    """Everything as text that is already rounded, so nothing downstream calculates."""

    changes = find_changes(account)
    compared = can_compare(account)
    return {
        "account": account.name,
        "day": account.settled.isoformat(),
        "read_at": account.read_at.isoformat(),
        "daily": [{"day": day.isoformat(), "cost": f"{cost:.2f}"} for day, cost in daily_totals(account).items()],
        # Without enough history or access, no change found says nothing.
        "compared": compared,
        "month": _month(account, changes) if compared else None,
        "changes": [_change(change) for change in changes],
        "savings": [_saving(saving) for saving in find_savings(account)],
        # Shown with the reason, so that a rule never looks like "nothing found".
        "left_out": [{"id": saving.id, "title": saving.title, "why": why} for saving, why in find_left_out(account)],
        "gaps": _gaps(account),
    }


def _gaps(account: Account) -> list[str]:
    """What couldn't be read, and a last day that has no costs yet."""

    gaps = list(account.gaps)
    if account.costs and all(cost.day != account.settled for cost in account.costs):
        gaps.append(f"costs of {account.settled}: there are none yet, so nothing was compared")
    return gaps


def _month(account: Account, changes: list[Change]) -> dict[str, str]:
    """How much the changes matter: a usual month, and a month if all of them last."""

    usual, change = usual_month(account), sum((c.monthly for c in changes), Decimal(0))
    return {"usual": money(usual), "change": money(change), "if_it_lasts": money(usual + change)}


def _words(event: str) -> str:
    """`CreateNatGateway` as "create NAT gateway"."""

    parts = re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+", re.sub(r"\d.*", "", event))
    return " ".join(ACRONYMS.get(part, part if part.isupper() else part.lower()) for part in parts)


def _change(change: Change) -> dict[str, Any]:
    return {
        "service": change.service,
        "title": SERVICES.get(change.service, change.service),
        "cost": money(change.cost),
        "usual": money(change.usual),
        "monthly": money(change.monthly),
        "is_new": change.is_new,
        "usage": [{"name": name, "change": money(amount)} for name, amount in change.usage],
        "activity": [
            {"name": a.name, "words": _words(a.name), "count": a.count, "first": a.first.isoformat(), "resources": list(a.resources[:5])}
            for a in change.activity
        ],
    }


def _saving(saving: Saving) -> dict[str, Any]:
    return {
        "id": saving.id,
        "kind": saving.kind,
        "title": saving.title,
        "estimate": saving.estimate,
        "basis": saving.basis,
        "evidence": [{"name": name, "value": value} for name, value in saving.evidence],
        "risk": saving.risk,
        # What the rules in `domain/never_suggest.py` go by, for the last look before it is sent.
        "low": None if saving.low is None else str(saving.low),
        "high": None if saving.high is None else str(saving.high),
        "resources": [{"name": r.name, "what": r.what, "region": r.region, "arn": r.arn} for r in saving.resources],
    }


def issue_body(saving: dict[str, Any], account: str) -> str:
    """What the approver sees and the issue says, word for word."""

    evidence = "\n".join(f"- {item['name']}: {item['value']}" for item in saving["evidence"])
    return (
        f"**Saves:** {saving['estimate']} ({saving['basis']})\n\n**Account:** {account}\n\n"
        f"**Evidence**\n{evidence}\n\n**Before you do it**\n{saving['risk']}\n"
    )
