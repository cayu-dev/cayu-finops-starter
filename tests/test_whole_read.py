"""`aws/collect.py` from end to end in two regions, on a stand-in for boto3 that answers every client."""

import asyncio
import base64
import gzip
import json
import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest

from aws import collect
from domain.account import Resource, parse_account
from domain.savings import find_left_out, find_savings
from integrations.aws import AWS, GLOBAL, REGIONAL, AwsSettings, tags_now

ARN = "arn:aws:ec2:us-east-1:1:instance/"
SAVES = {"savingsOpportunity": {"estimatedMonthlySavings": {"value": 10}}}
IDLE = {"resourceArn": f"{ARN}i-idle", "resourceId": "i-idle", "resourceType": "EC2Instance", "finding": "Idle", **SAVES}
GROUP = {"resourceArn": "arn:aws:autoscaling:x", "resourceId": "a-group", "resourceType": "AutoScalingGroup", "finding": "Idle", **SAVES}
LARGE = {
    "instanceArn": f"{ARN}i-large", "finding": "OVER_PROVISIONED", "currentInstanceType": "m5.xlarge",
    "recommendationOptions": [{"instanceType": "m5.large", "rank": 1, **SAVES}],
}  # fmt: skip
COST = {"Keys": ["Amazon Virtual Private Cloud", "PublicIPv4:IdleAddress"], "Metrics": {"UnblendedCost": {"Amount": "1"}, "UsageQuantity": {"Amount": "10"}}}
ANSWERS = {
    "get_caller_identity": {"Account": "1"},
    "get_cost_and_usage": {"ResultsByTime": [{"TimePeriod": {"Start": "2026-03-12"}, "Groups": [COST]}]},
    "get_savings_plans_purchase_recommendation": {"Metadata": {"GenerationTimestamp": "2026-03-13T00:00:00Z"}},
    "describe_addresses": {"Addresses": [{"AllocationId": "eipalloc-1", "Tags": [{"Key": "keep", "Value": "yes"}]}]},
    "lookup_events": {"Events": []},
}
ONLY_US = {
    "get_idle_recommendations": {"idleRecommendations": [IDLE, GROUP]},
    "get_ec2_instance_recommendations": {"instanceRecommendations": [LARGE]},
    "get_resources": {"ResourceTagMappingList": [{"ResourceARN": f"{ARN}i-large", "Tags": [{"Key": "keep", "Value": "yes"}]}]},
}
# Where a permission's prefix isn't the client's name. Knowing one's own account needs no permission.
PREFIXES = {"resourcegroupstaggingapi": "tag"}
FREE = {("sts", "get_caller_identity")}


class Refused(Exception):
    response = {"Error": {"Code": "AccessDenied"}}


@pytest.fixture
def read(monkeypatch, capsys):
    def run(*refused):
        called = set()

        def client(service, region_name):
            def answer(name, **request):
                called.add((service, name))
                if service in refused:
                    raise Refused
                return (ONLY_US if region_name == "us-east-1" else {}).get(name) or ANSWERS.get(name, {})

            class Client:
                def __getattr__(self, name):
                    return lambda **request: answer(name, **request)

            return Client()

        monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(Session=lambda *key: SimpleNamespace(client=client)))
        monkeypatch.setattr(collect, "EVENTS_PACE_SECONDS", 0)
        monkeypatch.setenv("FINOPS_REGIONS", "us-east-1,eu-west-1")
        monkeypatch.setenv("FINOPS_SECONDS", "60")
        monkeypatch.setenv("FINOPS_CHECKED_ON", "2026-03-14")
        collect.main()
        data = json.loads(gzip.decompress(base64.b64decode(capsys.readouterr().out)))
        assert data["real"] is True
        return parse_account(data), called

    return run


def test_every_call_is_allowed_by_the_policy_and_reachable_from_the_sandbox(read):
    _, called = read()
    allowed = {action.lower() for action in json.loads((AWS / "read-only-policy.json").read_text())["Statement"][0]["Action"]}
    asked = {f"{PREFIXES.get(service, service)}:{name.replace('_', '')}" for service, name in called - FREE}
    assert len(asked) > 5 and asked <= allowed
    assert {service for service, _ in called} <= {*REGIONAL, *GLOBAL}


def test_what_is_tagged_to_be_kept_is_left_out_and_so_is_what_has_unknown_tags(read):
    account, _ = read()
    assert account.gaps == ()
    assert [s.resources[0].name for s in find_savings(account)] == ["i-idle"]
    # The same address stands for both regions. What is in an Auto Scaling group isn't read.
    assert {saving.resources[0].name: why.split()[0] for saving, why in find_left_out(account)} == {
        "i-large": "Kept.", "a-group": "Which", "eipalloc-1": "Kept.",
    }  # fmt: skip


def test_the_last_look_reads_the_tags_of_each_kind_as_the_check_does(read, monkeypatch):
    monkeypatch.setattr("integrations.aws.credentials", lambda settings: '{"access_key_id": "a", "secret_access_key": "b"}')
    settings = AwsSettings(regions=("us-east-1",))
    account, _ = read()
    aws = sys.modules["boto3"].Session()
    looked = [s.resources[0] for s in [*find_savings(account), *(saving for saving, _ in find_left_out(account))]]
    assert {r.what for r in looked} == {"EC2Instance", "AutoScalingGroup", "Address"}
    unread = tuple(replace(resource, tags=None) for resource in looked)
    assert asyncio.run(tags_now(settings, unread)) == tuple(looked)
    for resource in looked:
        # Another account knows nothing of it, which must not look like "no tags".
        elsewhere = replace(resource, arn=resource.arn.replace(":1:", ":2:"))
        [there] = asyncio.run(tags_now(settings, (elsewhere,)))
        assert there.tags is None
    # An address that is used by now is unknown, so it isn't released.
    assert collect.tags_now(aws, "Address", "us-east-1", "eipalloc-used", "") is None


def test_a_last_look_that_fails_knows_nothing(monkeypatch):
    monkeypatch.setattr("integrations.aws.credentials", lambda settings: 1 / 0)
    known = Resource("i-1", "EC2Instance", "us-east-1", f"{ARN}i-1", {})
    [resource] = asyncio.run(tags_now(AwsSettings(regions=("us-east-1",)), (known,)))
    assert resource.tags is None


def test_a_refused_read_is_a_gap_and_the_rest_goes_on(read):
    account, _ = read("resourcegroupstaggingapi", "cloudtrail")
    assert {"tags in us-east-1: AccessDenied", "events in eu-west-1: AccessDenied"} <= {*account.gaps}
    assert account.costs and find_savings(account) == []
    assert "i-idle" in {saving.resources[0].name for saving, _ in find_left_out(account)}
