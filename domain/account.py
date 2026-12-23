"""What one read of an AWS account holds. `aws/collect.py` writes it and `sample/account.py`
makes one up, so everything after the read works the same with or without an AWS account."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class Cost:
    """One day of one line of the bill: a service and a usage type."""

    day: date
    service: str
    usage: str
    amount: Decimal
    quantity: Decimal


@dataclass(frozen=True)
class Event:
    """A change someone or something made, from CloudTrail, and the service whose bill it moves."""

    at: datetime
    service: str
    name: str
    resources: tuple[str, ...]


@dataclass(frozen=True)
class Resource:
    """One thing in AWS. Two regions or accounts may each have an `orders`, so only `arn` tells them apart."""

    name: str
    # AWS's word for what it is, such as "RDSDBInstance".
    what: str
    region: str
    arn: str
    # None when they couldn't be read, which is not the same as having none.
    tags: Mapping[str, str] | None


@dataclass(frozen=True)
class Finding:
    """A Compute Optimizer finding. `options` are AWS's alternatives for an oversized resource,
    best first; an idle or unattached resource has none."""

    resource: Resource
    finding: str
    description: str
    monthly_savings: Decimal
    lookback_days: Decimal
    metrics: tuple[tuple[str, str], ...] = ()
    current: str = ""
    options: tuple[Option, ...] = ()


@dataclass(frozen=True)
class Option:
    name: str
    monthly_savings: Decimal
    performance_risk: Decimal


@dataclass(frozen=True)
class Snapshot:
    resource: Resource
    volume: str
    size_gb: int
    created: date


@dataclass(frozen=True)
class Plan:
    """A Savings Plan that AWS's Cost Explorer recommends buying."""

    type: str
    term_years: int
    payment: str
    hourly_commitment: Decimal
    monthly_savings: Decimal
    lookback_days: int


@dataclass(frozen=True)
class Account:
    # AWS's own number for it. `name` is only what people call it.
    id: str
    name: str
    read_at: datetime
    # The last day whose cost is complete enough to judge.
    settled: date
    costs: tuple[Cost, ...]
    events: tuple[Event, ...]
    idle: tuple[Finding, ...]
    oversized: tuple[Finding, ...]
    # Addresses attached to nothing, and snapshots whose volume is gone and no image uses.
    unused_addresses: tuple[Resource, ...]
    orphan_snapshots: tuple[Snapshot, ...]
    plans: tuple[Plan, ...]
    # What couldn't be read, and why. Shown to people, so a gap never looks like "nothing found".
    gaps: tuple[str, ...]


def _resource(item: Mapping[str, Any], what: str) -> Resource:
    return Resource(item["resource"], what, item["region"], item["arn"], item.get("tags"))


def _finding(item: Mapping[str, Any]) -> Finding:
    return Finding(
        resource=_resource(item, item["kind"]),
        finding=item["finding"],
        description=item.get("description", ""),
        monthly_savings=Decimal(str(item["monthly_savings"])),
        lookback_days=Decimal(str(item["lookback_days"])),
        metrics=tuple((name, value) for name, value in item.get("metrics", [])),
        current=item.get("current", ""),
        options=tuple(
            Option(o["name"], Decimal(str(o["monthly_savings"])), Decimal(str(o["performance_risk"])))
            for o in item.get("options", [])
        ),
    )


def parse_account(data: Mapping[str, Any]) -> Account:
    return Account(
        id=data["id"],
        name=data["name"],
        read_at=datetime.fromisoformat(data["read_at"]),
        settled=date.fromisoformat(data["settled"]),
        costs=tuple(
            Cost(date.fromisoformat(c["day"]), c["service"], c["usage"], Decimal(c["amount"]), Decimal(c["quantity"]))
            for c in data["costs"]
        ),
        events=tuple(
            Event(datetime.fromisoformat(e["at"]), e["service"], e["name"], tuple(e["resources"]))
            for e in data["events"]
        ),
        idle=tuple(_finding(f) for f in data["idle"]),
        oversized=tuple(_finding(f) for f in data["oversized"]),
        unused_addresses=tuple(_resource(a, "Address") for a in data["unused_addresses"]),
        orphan_snapshots=tuple(
            Snapshot(_resource(s, "Snapshot"), s["volume"], int(s["size_gb"]), date.fromisoformat(s["created"]))
            for s in data["orphan_snapshots"]
        ),
        plans=tuple(
            Plan(
                p["type"], int(p["term_years"]), p["payment"], Decimal(p["hourly_commitment"]),
                Decimal(p["monthly_savings"]), int(p["lookback_days"]),
            )
            for p in data["plans"]
        ),
        gaps=tuple(data["gaps"]),
    )  # fmt: skip
