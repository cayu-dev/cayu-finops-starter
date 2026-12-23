"""Savings a person could approve, each with its evidence, an estimate and what could go wrong.

Idle and oversized resources and Savings Plans come from AWS's own recommendations. Unused
addresses and leftover snapshots are priced from what this account pays, never from a price list
that goes out of date."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from domain.account import Account, Finding, Resource
from domain.money import HOURS_PER_MONTH, HOURS_PER_TERM_YEAR, money
from domain.never_suggest import why_never

# AWS's names for what it recommends on, in words. One that isn't here keeps AWS's name.
KINDS = {
    "EC2Instance": "EC2 server",
    "AutoScalingGroup": "group of EC2 servers",
    "EBSVolume": "EBS disk",
    "ECSService": "ECS service",
    "RDSDBInstance": "RDS database",
    "NatGateway": "NAT gateway",
    "DynamoDBTable": "DynamoDB table",
    "ElastiCacheCluster": "ElastiCache cache",
    "MemoryDBCluster": "MemoryDB cluster",
    "DocumentDBCluster": "DocumentDB cluster",
    "WorkSpaces": "WorkSpaces desktop",
    "SageMakerEndpoint": "SageMaker endpoint",
}
LEFTOVER, IDLE, OVERSIZED, COMMITMENT = "leftover", "idle", "oversized", "commitment"


@dataclass(frozen=True)
class Saving:
    # The same waste has the same id every day, so an answer to it is remembered. It holds the account and
    # the ARN, so that no two resources share an answer.
    id: str
    # EVERYTHING that acting on it would change or delete, the one it is about first. `domain/never_suggest.py`
    # looks at each.
    resources: tuple[Resource, ...]
    # One of the four above.
    kind: str
    title: str
    # Per month. `low` is zero when only an upper bound is known; None when nothing prices it.
    low: Decimal | None
    high: Decimal | None
    basis: str
    evidence: tuple[tuple[str, str], ...]
    risk: str

    @property
    def estimate(self) -> str:
        if self.high is None or self.low is None:
            return "not priced"
        if self.low == self.high:
            return f"{money(self.high)} a month"
        return f"up to {money(self.high)} a month" if not self.low else f"{money(self.low)} to {money(self.high)} a month"


def paid_rates(account: Account, usage: str) -> tuple[Decimal, Decimal] | None:
    """The lowest and highest price this account paid per unit of a usage type. AWS puts a region
    prefix before most of them (`EUW1-EBS:SnapshotUsage`), so any region's line counts. A credit
    or a correction is negative and is no price."""

    rates = [c.amount / c.quantity for c in account.costs if c.quantity > 0 and c.amount > 0 and c.usage.endswith(usage)]
    return (min(rates), max(rates)) if rates else None


def _metrics(finding: Finding) -> tuple[tuple[str, str], ...]:
    return (("Watched for", f"{finding.lookback_days.normalize():f} days"), *finding.metrics)


def _idle(account: Account) -> list[Saving]:
    savings = []
    for found in account.idle:
        it, unattached = found.resource, found.finding.lower() == "unattached"
        # Deleting a server deletes its disks too, and nobody looked at those.
        action = "Delete unattached" if unattached else "Stop idle" if it.what == "EC2Instance" else "Stop or delete idle"
        savings.append(
            Saving(
                id=f"idle:{it.arn}", resources=(it,),
                kind=LEFTOVER if unattached else IDLE,
                title=f"{action} {KINDS.get(it.what, it.what)} {it.name}",
                low=found.monthly_savings, high=found.monthly_savings,
                basis="AWS Compute Optimizer's estimate",
                evidence=(("Region", it.region), ("AWS says", found.description or found.finding), *_metrics(found)),
                risk=(
                    "Deleting it deletes its data. Take a snapshot first if unsure."
                    if unattached
                    else "It may be a standby or run only at certain times, such as month end. Ask its owner first."
                ),
            )
        )  # fmt: skip
    return savings


def _oversized(account: Account) -> list[Saving]:
    # Removing an idle resource saves more than shrinking it: never suggest both.
    idle = {found.resource.arn for found in account.idle}
    savings = []
    for found in account.oversized:
        options = [option for option in found.options if option.monthly_savings > 0]
        if found.resource.arn in idle or not options:
            continue
        it, best = found.resource, options[0]
        savings.append(
            Saving(
                id=f"oversized:{it.arn}:{best.name}", resources=(it,),
                kind=OVERSIZED,
                title=f"Move {KINDS.get(it.what, it.what)} {it.name} from {found.current} to {best.name}",
                low=best.monthly_savings, high=best.monthly_savings,
                basis="AWS Compute Optimizer's estimate for its highest-ranked option that saves money",
                evidence=(
                    ("Region", it.region), *_metrics(found),
                    ("Performance risk, by AWS (0 none, 4 high)", f"{best.performance_risk.normalize():f}"),
                ),
                risk="Resizing restarts it, and too small a size slows whatever runs on it.",
            )
        )  # fmt: skip
    return savings


def _addresses(account: Account) -> list[Saving]:
    rates = paid_rates(account, "PublicIPv4:IdleAddress")
    return [
        Saving(
            id=f"address:{address.arn}", resources=(address,),
            kind=LEFTOVER,
            title=f"Release unused IP address {address.name}",
            low=rates and rates[0] * HOURS_PER_MONTH, high=rates and rates[1] * HOURS_PER_MONTH,
            basis="What this account pays per idle address and hour",
            evidence=(("Region", address.region), ("Attached to", "nothing")),
            risk="The address can't be had back. Check that no DNS record or allowlist names it.",
        )
        for address in account.unused_addresses
    ]  # fmt: skip


def _snapshots(account: Account) -> list[Saving]:
    rates = paid_rates(account, "EBS:SnapshotUsage")
    return [
        Saving(
            id=f"snapshot:{snapshot.resource.arn}", resources=(snapshot.resource,),
            kind=LEFTOVER,
            title=f"Delete leftover snapshot {snapshot.resource.name}",
            # AWS bills the blocks a snapshot stores, which it doesn't report: the volume's size
            # is the most they can be.
            low=rates and Decimal(0), high=rates and rates[1] * snapshot.size_gb,
            basis="At most the volume's full size, at what this account pays per GB",
            evidence=(
                ("Region", snapshot.resource.region), ("Created", snapshot.created.isoformat()),
                ("Volume", f"{snapshot.volume}, deleted"), ("Volume size", f"{snapshot.size_gb} GB"),
            ),
            risk="It may be the last copy of that volume's data.",
        )
        for snapshot in account.orphan_snapshots
    ]  # fmt: skip


def _commitments(account: Account) -> list[Saving]:
    return [
        Saving(
            id=f"commitment:{account.id}:{plan.type}:{plan.term_years}:{plan.payment}",
            resources=(Resource(f"{plan.type} Savings Plan", "SavingsPlan", region="", arn=f"arn:aws:savingsplans::{account.id}:", tags={}),),
            kind=COMMITMENT,
            title=f"Commit to a {plan.term_years}-year {plan.type} Savings Plan",
            low=plan.monthly_savings, high=plan.monthly_savings,
            basis=f"AWS Cost Explorer's estimate from the last {plan.lookback_days} days",
            evidence=(
                ("Commitment", f"{money(plan.hourly_commitment)} an hour for {plan.term_years} year{'s' if plan.term_years > 1 else ''}"),
                ("Total committed", money(plan.hourly_commitment * HOURS_PER_TERM_YEAR * plan.term_years)),
                ("Payment", plan.payment),
            ),
            risk="It can't be cancelled: you pay the full commitment even if you use less. Clear other waste first.",
        )
        for plan in account.plans
    ]  # fmt: skip


def find_savings(account: Account) -> list[Saving]:
    """What may be suggested, largest first; the ones nothing prices come last."""

    return [saving for saving in _find_all(account) if why_never(saving) is None]


def find_left_out(account: Account) -> list[tuple[Saving, str]]:
    """What would be a saving but must never be suggested, and why."""

    return [(saving, why) for saving in _find_all(account) if (why := why_never(saving))]


def _find_all(account: Account) -> list[Saving]:
    found = [*_idle(account), *_oversized(account), *_addresses(account), *_snapshots(account), *_commitments(account)]
    return sorted(found, key=lambda saving: -(saving.high if saving.high is not None else Decimal(-1)))


def saving_from(data: dict[str, Any], resources: tuple[Resource, ...]) -> Saving:
    """A saving as a report holds it (`domain/report.py`), with its resources as they are now."""

    return Saving(
        id=data["id"], resources=resources, kind=data["kind"], title=data["title"],
        low=None if data["low"] is None else Decimal(data["low"]), high=None if data["high"] is None else Decimal(data["high"]),
        basis=data["basis"], evidence=tuple((item["name"], item["value"]) for item in data["evidence"]), risk=data["risk"],
    )  # fmt: skip
