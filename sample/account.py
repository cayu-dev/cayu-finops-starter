"""Velomarrow: a small shop that sells bicycles online. Nothing here comes from a real account.

Its story: on the last day someone added a NAT gateway and the network bill jumped. A report
server is idle, and so is a standby that has to stay. The web server is too big. A disk, an address
and a snapshot were left behind, and so was a disk whose tag says to keep it. Steady use would suit a
Savings Plan."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

# A fixed day, long past, so that nothing here depends on when it runs.
SETTLED = date(2026, 3, 12)
DAYS = 30
# Service, usage type, units a day, price a unit. The prices are made up too.
LINES = (
    ("Amazon Elastic Compute Cloud - Compute", "BoxUsage:m5.2xlarge", "24", "0.40"),
    ("Amazon Elastic Compute Cloud - Compute", "BoxUsage:m5.large", "24", "0.10"),
    ("Amazon Relational Database Service", "InstanceUsage:db.m5.large", "24", "0.20"),
    ("EC2 - Other", "EBS:VolumeUsage.gp3", "20", "0.08"),
    ("EC2 - Other", "EBS:SnapshotUsage", "10", "0.05"),
    ("Amazon Virtual Private Cloud", "USE1-PublicIPv4:IdleAddress", "24", "0.005"),
    ("Amazon Simple Storage Service", "TimedStorage-ByteHrs", "30", "0.023"),
)
# What a model could say about it, written by a person. Without a model the page shows this.
EXPLANATION = """\
The network bill went up. It was $21.18 on March 12 and is usually $2.10, which comes to $580.74 more a month if it lasts.

The day before, someone added a NAT gateway, nat-sample1. A NAT gateway lets private servers reach the internet, and costs \
money for every hour and for everything sent through it. That may be the cause, but it isn't proven.

Ask the platform team whether it should stay, and what sends so much through it."""


def sample_account() -> dict[str, Any]:
    """What `aws/collect.py` would write for Velomarrow, but without `real`, so nothing about it is sent anywhere."""

    costs = []
    for back in range(DAYS):
        day = SETTLED - timedelta(days=back)
        for service, usage, quantity, price in LINES:
            # A little less traffic at weekends, so the usual cost has a range, as a real one does.
            units = Decimal(quantity) * (Decimal("0.9") if service.endswith("Storage Service") and day.weekday() > 4 else 1)
            costs.append(_cost(day, service, usage, units, Decimal(price)))
    costs.append(_cost(SETTLED, "EC2 - Other", "NatGateway-Hours", Decimal(24), Decimal("0.045")))
    costs.append(_cost(SETTLED, "EC2 - Other", "NatGateway-Bytes", Decimal(400), Decimal("0.045")))
    return {
        "explanation": EXPLANATION,
        "id": "velomarrow",
        "name": "Velomarrow (made up)",
        "read_at": f"{SETTLED + timedelta(days=2)}T06:00:00+00:00",
        "settled": SETTLED.isoformat(),
        "costs": costs,
        "events": [
            {"at": f"{SETTLED - timedelta(days=9)}T10:00:00+00:00", "service": "Amazon Simple Storage Service",
             "name": "CreateBucket", "resources": ["velomarrow-photos"]},
            {"at": f"{SETTLED - timedelta(days=1)}T16:20:00+00:00", "service": "EC2 - Other",
             "name": "CreateNatGateway", "resources": ["nat-sample1"]},
        ],
        "idle": [
            {"resource": "i-sample-reports", "arn": _arn("instance/i-sample-reports"), "kind": "EC2Instance", "region": "us-east-1", "finding": "Idle",
             "description": "Almost no processor or network use", "monthly_savings": "73.05", "lookback_days": 14,
             "metrics": [["Highest processor use", "1.2%"]], "tags": {"team": "finance"}},
            # Idle on purpose: `domain/never_suggest.py` keeps it from being suggested.
            {"resource": "i-sample-standby", "arn": _arn("instance/i-sample-standby"), "kind": "EC2Instance", "region": "us-east-1", "finding": "Idle",
             "description": "Almost no processor or network use", "monthly_savings": "73.05", "lookback_days": 14,
             "metrics": [["Highest processor use", "0.8%"]], "tags": {"team": "platform"}},
            {"resource": "vol-sample-old", "arn": _arn("volume/vol-sample-old"), "kind": "EBSVolume", "region": "us-east-1", "finding": "Unattached",
             "description": "Attached to no instance", "monthly_savings": "16.00", "lookback_days": 32, "tags": {}},
            # Kept on purpose too, which only its tag says.
            {"resource": "vol-sample-ledger", "arn": _arn("volume/vol-sample-ledger"), "kind": "EBSVolume", "region": "us-east-1", "finding": "Unattached",
             "description": "Attached to no instance", "monthly_savings": "8.00", "lookback_days": 32,
             "tags": {"team": "finance", "keep": "yes"}},
        ],
        "oversized": [
            {"resource": "i-sample-web", "arn": _arn("instance/i-sample-web"), "kind": "EC2Instance", "region": "us-east-1", "finding": "Overprovisioned",
             "monthly_savings": "146.10", "lookback_days": 14, "current": "m5.2xlarge",
             "metrics": [["Highest processor use", "22%"]], "tags": {"team": "shop"},
             "options": [{"name": "m5.xlarge", "monthly_savings": "146.10", "performance_risk": "1"}]},
        ],
        "unused_addresses": [{"resource": "eipalloc-sample1", "arn": _arn("elastic-ip/eipalloc-sample1"), "region": "us-east-1", "tags": {}}],
        "orphan_snapshots": [
            {"resource": "snap-sample1", "arn": _arn("snapshot/snap-sample1"), "region": "us-east-1", "volume": "vol-sample-gone", "size_gb": 200,
             "created": "2025-06-01", "tags": {}},
        ],
        "plans": [
            {"type": "Compute", "term_years": 1, "payment": "No upfront", "hourly_commitment": "0.30",
             "monthly_savings": "58.40", "lookback_days": 30},
        ],
        "gaps": [],
    }  # fmt: skip


def _arn(what: str) -> str:
    return f"arn:aws:ec2:us-east-1:velomarrow:{what}"


def _cost(day: date, service: str, usage: str, quantity: Decimal, price: Decimal) -> dict[str, str]:
    return {"day": day.isoformat(), "service": service, "usage": usage, "amount": str(quantity * price), "quantity": str(quantity)}
