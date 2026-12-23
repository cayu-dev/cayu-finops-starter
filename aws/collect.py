"""Reads one AWS account and prints what `domain/account.py` parses, gzipped and in base64.

It runs inside the sandbox with only Python and boto3, so it imports nothing of the project. It
only reads. Anything AWS refuses is written to `gaps` with the reason and the rest goes on."""

from __future__ import annotations

import base64
import gzip
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta

# Cost Explorer has one endpoint, in us-east-1.
BILLING_REGION = "us-east-1"
# Two weeks to compare with, and the same again so a person sees a month.
DAYS = 30
# AWS refreshes costs at least once a day, so the day before yesterday has had a full refresh.
SETTLED_AFTER_DAYS = 2
# CloudTrail's published rate for LookupEvents: two calls a second in a region.
EVENTS_PACE_SECONDS = 0.5
# The events that start, stop or resize something billed, by the service whose bill they move.
# CloudTrail can be asked for one name at a time, and a busy account has far too many events to
# read them all. Add a name here when a change's cause is missing.
EC2, EC2_OTHER = "Amazon Elastic Compute Cloud - Compute", "EC2 - Other"
CAUSES = {
    EC2: ("RunInstances", "StartInstances", "StopInstances", "TerminateInstances", "ModifyInstanceAttribute",
          "CreateAutoScalingGroup", "UpdateAutoScalingGroup", "CreateFleet"),
    EC2_OTHER: ("CreateNatGateway", "DeleteNatGateway", "CreateVolume", "DeleteVolume", "ModifyVolume",
                "CreateSnapshot", "DeleteSnapshot"),
    "Amazon Virtual Private Cloud": ("AllocateAddress", "ReleaseAddress", "CreateVpcEndpoint", "DeleteVpcEndpoints"),
    "Amazon Elastic Load Balancing": ("CreateLoadBalancer", "DeleteLoadBalancer"),
    "Amazon Relational Database Service": (
        "CreateDBInstance", "DeleteDBInstance", "ModifyDBInstance", "StartDBInstance", "StopDBInstance",
        "CreateDBCluster", "DeleteDBCluster", "ModifyDBCluster", "RestoreDBInstanceFromDBSnapshot",
        "RestoreDBInstanceToPointInTime"),
    "Amazon Elastic Container Service for Kubernetes": ("CreateCluster", "DeleteCluster", "CreateNodegroup"),
    "Amazon Elastic Container Service": ("CreateService", "UpdateService", "DeleteService"),
    "Amazon ElastiCache": ("CreateCacheCluster", "DeleteCacheCluster", "CreateReplicationGroup",
                           "ModifyReplicationGroup", "DeleteReplicationGroup"),
    "Amazon EC2 Container Registry (ECR)": ("PutImage", "BatchDeleteImage", "PutLifecyclePolicy"),
    "Amazon Simple Storage Service": ("CreateBucket", "DeleteBucket", "PutBucketLifecycle"),
    "AWS Lambda": ("CreateFunction20150331", "UpdateFunctionConfiguration20150331v2"),
    "Amazon SageMaker": ("CreateEndpoint", "DeleteEndpoint", "CreateNotebookInstance"),
    "CodeBuild": ("StartBuild", "UpdateProject"),
}  # fmt: skip
# Services share event names (EKS and ECS both have CreateCluster), so an event counts only when
# it came from its own service.
SOURCES = {
    EC2: ("ec2", "autoscaling"),
    EC2_OTHER: ("ec2",),
    "Amazon Virtual Private Cloud": ("ec2",),
    "Amazon Elastic Load Balancing": ("elasticloadbalancing",),
    "Amazon Relational Database Service": ("rds",),
    "Amazon Elastic Container Service for Kubernetes": ("eks",),
    "Amazon Elastic Container Service": ("ecs",),
    "Amazon ElastiCache": ("elasticache",),
    "Amazon EC2 Container Registry (ECR)": ("ecr",),
    "Amazon Simple Storage Service": ("s3",),
    "AWS Lambda": ("lambda",),
    "Amazon SageMaker": ("sagemaker",),
    "CodeBuild": ("codebuild",),
}


def main() -> None:
    import boto3

    regions = os.environ["FINOPS_REGIONS"].split(",")
    deadline = time.monotonic() + float(os.environ["FINOPS_SECONDS"])
    aws = boto3.Session()
    now = datetime.now(UTC)
    settled = date.fromisoformat(os.environ["FINOPS_CHECKED_ON"]) - timedelta(days=SETTLED_AFTER_DAYS)
    gaps: list[str] = []

    def attempt(what, read, default):
        try:
            return read()
        except Exception as error:
            code = getattr(error, "response", {}).get("Error", {}).get("Code") or type(error).__name__
            gaps.append(f"{what}: {code}")
            return default

    account = aws.client("sts", region_name=BILLING_REGION).get_caller_identity()["Account"]
    billing = aws.client("ce", region_name=BILLING_REGION)
    found = {
        # Only what was read from an account may be proposed or posted (`operations/daily.py`).
        "real": True,
        "id": account,
        "name": os.environ.get("FINOPS_ACCOUNT_NAME") or account,
        "read_at": now.isoformat(),
        "settled": settled.isoformat(),
        "costs": attempt("costs", lambda: costs(billing, account, settled), []),
        "plans": attempt("Savings Plans", lambda: plans(billing, account), []),
        "idle": [], "oversized": [], "unused_addresses": [], "orphan_snapshots": [], "events": [],
        "gaps": gaps,
    }  # fmt: skip
    for region in regions:
        optimizer = Optimizer(aws.client("compute-optimizer", region_name=region), region, gaps)
        ec2 = aws.client("ec2", region_name=region)
        tagging = aws.client("resourcegroupstaggingapi", region_name=region)
        tags = attempt(f"tags in {region}", lambda: tags_by_arn(tagging), None)
        found["idle"] += attempt(f"idle resources in {region}", lambda: idle(optimizer, region, tags), [])
        found["oversized"] += attempt(f"oversized servers in {region}", lambda: servers(optimizer, region, tags), [])
        found["oversized"] += attempt(f"oversized databases in {region}", lambda: databases(optimizer, region, tags), [])
        found["unused_addresses"] += attempt(f"addresses in {region}", lambda: addresses(ec2, region, account), [])
        found["orphan_snapshots"] += attempt(f"snapshots in {region}", lambda: snapshots(ec2, region, account), [])
    # Each region has its own rate limit, so the regions are asked at the same time.
    billed = {cost["service"] for cost in found["costs"]}

    def region_events(region):
        trail = aws.client("cloudtrail", region_name=region)
        return attempt(f"events in {region}", lambda: changes(trail, billed, settled, deadline), ([], []))

    with ThreadPoolExecutor(len(regions)) as pool:
        for region, (events, unread) in zip(regions, pool.map(region_events, regions), strict=True):
            found["events"] += events
            if unread:
                gaps.append(f"events in {region}: not all read in the time given ({', '.join(unread)})")
    sys.stdout.write(base64.b64encode(gzip.compress(json.dumps(found).encode())).decode())


def pages(call, key, token_in="nextToken", token_out="nextToken", **request):
    while True:
        answer = call(**request)
        yield from answer.get(key) or []
        if not answer.get(token_out):
            return
        request[token_in] = answer[token_out]


def costs(billing, account, settled):
    request = {
        "TimePeriod": {"Start": str(settled - timedelta(days=DAYS - 1)), "End": str(settled + timedelta(days=1))},
        "Granularity": "DAILY",
        "Metrics": ["UnblendedCost", "UsageQuantity"],
        "GroupBy": [{"Type": "DIMENSION", "Key": "SERVICE"}, {"Type": "DIMENSION", "Key": "USAGE_TYPE"}],
        # An organization's main account answers for every member unless asked for one. Credits,
        # refunds and tax would hide what the usage itself costs.
        "Filter": {"And": [
            {"Dimensions": {"Key": "LINKED_ACCOUNT", "Values": [account]}},
            {"Not": {"Dimensions": {"Key": "RECORD_TYPE", "Values": ["Credit", "Refund", "Tax"]}}},
        ]},
    }  # fmt: skip
    return [
        {
            "day": day["TimePeriod"]["Start"], "service": group["Keys"][0], "usage": group["Keys"][1],
            "amount": group["Metrics"]["UnblendedCost"]["Amount"],
            "quantity": group["Metrics"]["UsageQuantity"]["Amount"],
        }
        for day in pages(billing.get_cost_and_usage, "ResultsByTime", "NextPageToken", "NextPageToken", **request)
        for group in day["Groups"]
    ]  # fmt: skip


def plans(billing, account):
    """AWS's latest recommendation for the most flexible plan with the shortest commitment."""

    # LINKED: an organization's main account would otherwise be advised on every member's usage.
    request = {
        "AccountScope": "LINKED", "SavingsPlansType": "COMPUTE_SP", "TermInYears": "ONE_YEAR",
        "PaymentOption": "NO_UPFRONT", "LookbackPeriodInDays": "THIRTY_DAYS",
    }  # fmt: skip
    details = []
    while True:
        answer = billing.get_savings_plans_purchase_recommendation(**request)
        details += answer.get("SavingsPlansPurchaseRecommendation", {}).get("SavingsPlansPurchaseRecommendationDetails", [])
        if not answer.get("NextPageToken"):
            break
        request["NextPageToken"] = answer["NextPageToken"]
    return [
        {
            "type": "Compute", "term_years": 1, "payment": "No upfront", "lookback_days": 30,
            "hourly_commitment": item["HourlyCommitmentToPurchase"],
            "monthly_savings": item["EstimatedMonthlySavingsAmount"],
        }
        for item in details
        if item.get("AccountId", account) == account
    ]  # fmt: skip


class Optimizer:
    """Compute Optimizer, which can answer with some recommendations and some errors at once.
    The errors become gaps."""

    def __init__(self, client, region, gaps):
        self.client, self.region, self.gaps = client, region, gaps

    def __getattr__(self, name):
        def call(**request):
            answer = getattr(self.client, name)(**request)
            for code in sorted({error.get("code", "unknown") for error in answer.get("errors") or []}):
                self.gaps.append(f"some of {name.removeprefix('get_').replace('_', ' ')} in {self.region}: {code}")
            return answer

        return call


# What is looked up for its tags, as Compute Optimizer and as the tagging API call it. A kind that isn't here
# is never suggested when it is idle: see `TAKES_OTHERS` in `domain/never_suggest.py`.
TAGGED = {
    "EC2Instance": "ec2:instance", "EBSVolume": "ec2:volume", "NatGateway": "ec2:natgateway",
    "RDSDBInstance": "rds:db", "ECSService": "ecs:service", "DynamoDBTable": "dynamodb:table",
}  # fmt: skip


def named(tags):
    return {tag["Key"]: tag["Value"] for tag in tags or []}


def tags_by_arn(tagging):
    paged = {"token_in": "PaginationToken", "token_out": "PaginationToken"}
    found = pages(tagging.get_resources, "ResourceTagMappingList", ResourceTypeFilters=list(TAGGED.values()), **paged)
    return {resource["ResourceARN"]: named(resource["Tags"]) for resource in found}


def tags_of(tags, kind, arn):
    """None when they aren't known. A resource AWS left out of its answer has no tags."""

    return None if tags is None or kind not in TAGGED else tags.get(arn, {})


def tags_now(aws, what, region, name, arn):
    """The tags of one resource at this moment, for the last look before an approved saving is sent."""

    if what == "SavingsPlan":
        return {}
    if what in TAGGED:
        return tags_of(tags_by_arn(aws.client("resourcegroupstaggingapi", region_name=region)), what, arn)
    ec2 = aws.client("ec2", region_name=region)
    if what == "Address":
        # The account isn't needed: one that is used by now isn't here, and stays unknown.
        return next((a["tags"] for a in addresses(ec2, region, "") if a["resource"] == name), None)
    if what == "Snapshot":
        return named(ec2.describe_snapshots(SnapshotIds=[name])["Snapshots"][0].get("Tags"))
    return None


def savings(item):
    # What is really saved, after any discount the account already has, when AWS knows it.
    for key in ("savingsOpportunityAfterDiscounts", "savingsOpportunity"):
        value = ((item.get(key) or {}).get("estimatedMonthlySavings") or {}).get("value")
        if value is not None:
            return str(value)
    return "0"


def metrics(item):
    return [[f"{m['statistic']} {m['name']}", f"{m['value']:g}"] for m in item.get("utilizationMetrics") or []]


def idle(optimizer, region, tags):
    return [
        {
            "resource": item["resourceId"], "arn": item["resourceArn"], "kind": item["resourceType"], "region": region,
            "finding": item["finding"],
            "description": item.get("findingDescription", ""), "monthly_savings": savings(item),
            "lookback_days": item.get("lookBackPeriodInDays", 0), "metrics": metrics(item),
            "tags": tags_of(tags, item["resourceType"], item["resourceArn"]),
        }
        for item in pages(optimizer.get_idle_recommendations, "idleRecommendations")
    ]  # fmt: skip


def oversized(item, arn, kind, region, tags, finding, current, options, name):
    return {
        "resource": arn.rsplit("/", 1)[-1].rsplit(":", 1)[-1], "arn": arn, "kind": kind, "region": region,
        "finding": finding, "tags": tags_of(tags, kind, arn),
        "monthly_savings": savings(options[0]) if options else "0", "current": current, "metrics": metrics(item),
        "lookback_days": item.get("lookBackPeriodInDays") or item.get("lookbackPeriodInDays") or 0,
        "options": [
            {"name": o[name], "monthly_savings": savings(o), "performance_risk": str(o.get("performanceRisk", 0))}
            for o in options
        ],
    }  # fmt: skip


def servers(optimizer, region, tags):
    return [
        oversized(item, item["instanceArn"], "EC2Instance", region, tags, item["finding"], item["currentInstanceType"],
                  sorted(item["recommendationOptions"], key=lambda o: o["rank"]), "instanceType")
        for item in pages(optimizer.get_ec2_instance_recommendations, "instanceRecommendations")
        if item["finding"].lower().replace("_", "") == "overprovisioned"
    ]  # fmt: skip


def databases(optimizer, region, tags):
    return [
        oversized(item, item["resourceArn"], "RDSDBInstance", region, tags, item["instanceFinding"],
                  item["currentDBInstanceClass"], sorted(item.get("instanceRecommendationOptions") or [], key=lambda o: o["rank"]), "dbInstanceClass")
        for item in pages(optimizer.get_rds_database_recommendations, "rdsDBRecommendations")
        if item.get("instanceFinding", "").lower() == "overprovisioned"
    ]  # fmt: skip


def ec2_arn(region, account, kind, name):
    return f"arn:aws:ec2:{region}:{account}:{kind}/{name}"


def addresses(ec2, region, account):
    return [
        {"resource": name, "arn": ec2_arn(region, account, "elastic-ip", name), "region": region, "tags": named(a.get("Tags"))}
        for a in ec2.describe_addresses()["Addresses"]
        for name in [a.get("AllocationId") or a["PublicIp"]]
        if not a.get("AssociationId") and not a.get("InstanceId")
    ]


def snapshots(ec2, region, account):
    paged = {"token_in": "NextToken", "token_out": "NextToken"}
    volumes = {v["VolumeId"] for v in pages(ec2.describe_volumes, "Volumes", **paged)}
    used = {
        disk["Ebs"]["SnapshotId"]
        for image in pages(ec2.describe_images, "Images", Owners=["self"], IncludeDisabled=True, **paged)
        for disk in image.get("BlockDeviceMappings", [])
        if disk.get("Ebs", {}).get("SnapshotId")
    }
    return [
        {
            "resource": s["SnapshotId"], "arn": ec2_arn(region, account, "snapshot", s["SnapshotId"]), "region": region,
            "volume": s["VolumeId"], "size_gb": s["VolumeSize"],
            "created": s["StartTime"].date().isoformat(), "tags": named(s.get("Tags")),
        }
        for s in pages(ec2.describe_snapshots, "Snapshots", OwnerIds=["self"], **paged)
        # A copied snapshot names no real volume (vol-ffffffff), and AWS Backup removes its own.
        if s["VolumeId"] not in volumes and s["VolumeId"] != "vol-ffffffff" and s["SnapshotId"] not in used
        and not any(tag["Key"].startswith("aws:backup:") for tag in s.get("Tags", []))
    ]  # fmt: skip


def changes(trail, billed, settled, deadline):
    """The `CAUSES` of the services this account pays for, on the last settled day and the day
    before, and the names there was no time to finish. Never who did it: a person's name isn't
    needed to explain a cost."""

    kept, unread = [], []
    start = datetime.combine(settled - timedelta(days=1), datetime.min.time(), UTC)
    for service, names in CAUSES.items():
        if service not in billed:
            continue
        sources = {f"{source}.amazonaws.com" for source in SOURCES[service]}
        for name in names:
            request = {
                "StartTime": start,
                "EndTime": start + timedelta(days=2),
                "LookupAttributes": [{"AttributeKey": "EventName", "AttributeValue": name}],
                "MaxResults": 50,
            }
            while True:
                if time.monotonic() > deadline:
                    unread.append(name)
                    break
                answer = trail.lookup_events(**request)
                time.sleep(EVENTS_PACE_SECONDS)
                for event in answer["Events"]:
                    # A refused call changed nothing.
                    if event.get("EventSource") in sources and not json.loads(event.get("CloudTrailEvent") or "{}").get("errorCode"):
                        resources = [r["ResourceName"] for r in event.get("Resources", []) if r.get("ResourceName")
                                     and not r.get("ResourceType", "").startswith("AWS::IAM")]
                        kept.append({"at": event["EventTime"].astimezone(UTC).isoformat(), "service": service,
                                     "name": name, "resources": resources})
                if not answer.get("NextToken"):
                    break
                request["NextToken"] = answer["NextToken"]
    return kept, unread


if __name__ == "__main__":
    main()
