"""The AWS read, against stand-ins for AWS's clients. No test here reaches AWS."""

import asyncio
import base64
import io
import json
import re
import tarfile
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import boto3
import pytest

from aws import collect
from domain.never_suggest import TAKES_OTHERS
from domain.savings import KINDS
from integrations.aws import (
    AWS,
    GLOBAL,
    REGIONAL,
    AwsReadFailed,
    AwsSettings,
    _library,
    _send_library,
    credentials,
    read_account,
    run_script,
    sandbox_host,
)

SETTLED = date(2026, 3, 12)
SOON = float("inf")
READ_ONLY = json.loads((AWS / "read-only-policy.json").read_text())


class Trail:
    """Answers LookupEvents from a list, one event a page."""

    def __init__(self, events):
        self.events = events
        self.asked = []

    def lookup_events(self, **request):
        name = request["LookupAttributes"][0]["AttributeValue"]
        self.asked.append(name)
        found = [e for e in self.events if e["EventName"] == name]
        at = int(request.get("NextToken", 0))
        answer = {"Events": found[at : at + 1]}
        if at + 1 < len(found):
            answer["NextToken"] = str(at + 1)
        return answer


def event(name, *resources, source="ec2", **detail):
    return {
        "EventSource": f"{source}.amazonaws.com",
        "EventName": name,
        "EventTime": datetime(2026, 3, 12, 9, tzinfo=UTC),
        "Resources": [{"ResourceName": r, "ResourceType": "AWS::EC2::Volume"} for r in resources],
        "CloudTrailEvent": json.dumps(detail),
    }


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(collect, "EVENTS_PACE_SECONDS", 0)


def test_only_the_causes_of_billed_services_are_asked_for_and_every_page_is_read():
    trail = Trail([event("CreateVolume", "vol-1"), event("CreateVolume", "vol-2")])
    kept, unread = collect.changes(trail, {collect.EC2_OTHER}, SETTLED, SOON)
    assert [e["resources"] for e in kept] == [["vol-1"], ["vol-2"]]
    assert {e["service"] for e in kept} == {collect.EC2_OTHER}
    assert set(trail.asked) == set(collect.CAUSES[collect.EC2_OTHER])
    assert unread == []


def test_a_refused_call_is_not_a_cause():
    trail = Trail([event("CreateVolume", "vol-1", errorCode="AccessDenied")])
    assert collect.changes(trail, {collect.EC2_OTHER}, SETTLED, SOON) == ([], [])


def test_another_services_event_of_the_same_name_is_not_a_cause():
    eks = "Amazon Elastic Container Service for Kubernetes"
    trail = Trail([event("CreateCluster", source="ecs"), event("CreateCluster", source="eks")])
    kept, _ = collect.changes(trail, {eks}, SETTLED, SOON)
    assert len(kept) == 1
    assert set(collect.SOURCES) == set(collect.CAUSES)


def test_errors_beside_recommendations_become_gaps():
    class Client:
        def get_idle_recommendations(self, **_):
            return {"idleRecommendations": [], "errors": [{"code": "AccessDenied"}, {"code": "AccessDenied"}]}

    gaps = []
    assert collect.idle(collect.Optimizer(Client(), "us-east-1", gaps), "us-east-1", {}) == []
    assert gaps == ["some of idle recommendations in us-east-1: AccessDenied"]


def test_a_plan_is_advised_only_on_this_accounts_usage():
    class Billing:
        def get_savings_plans_purchase_recommendation(self, **request):
            assert request["AccountScope"] == "LINKED"
            item = {"HourlyCommitmentToPurchase": "0.1", "EstimatedMonthlySavingsAmount": "9"}
            details = [{**item, "AccountId": "mine"}, {**item, "AccountId": "another"}]
            return {"SavingsPlansPurchaseRecommendation": {"SavingsPlansPurchaseRecommendationDetails": details}}

    assert len(collect.plans(Billing(), "mine")) == 1


def test_every_page_of_plans_is_read():
    class Billing:
        def __init__(self, *pages):
            self.pages = pages

        def get_savings_plans_purchase_recommendation(self, **request):
            at = int(request.get("NextPageToken", 0))
            more = {"NextPageToken": str(at + 1)} if at + 1 < len(self.pages) else {}
            return {"SavingsPlansPurchaseRecommendation": {"SavingsPlansPurchaseRecommendationDetails": self.pages[at]}, **more}

    item = {"HourlyCommitmentToPurchase": "0.1", "EstimatedMonthlySavingsAmount": "9"}
    assert len(collect.plans(Billing([{**item, "AccountId": "another"}], [{**item, "AccountId": "mine"}]), "mine")) == 1
    assert collect.plans(Billing([]), "mine") == []


def test_everything_aws_calls_idle_has_its_tags_looked_up_or_is_never_suggested():
    """AWS's own list, from boto3. A new kind fails here until someone finds out what stopping it takes along."""

    # With keys of its own, so that boto3 doesn't go looking for some.
    client = boto3.client("compute-optimizer", region_name="us-east-1", aws_access_key_id="fake", aws_secret_access_key="fake")
    kinds = client.meta.service_model.shape_for("IdleRecommendationResourceType").enum
    assert {*kinds} == {*collect.TAGGED, *TAKES_OTHERS} == {*KINDS}


def test_on_cayu_cloud_the_sandbox_uses_clouds_upstream_and_certificate(monkeypatch):
    monkeypatch.setenv("CAYU_CLOUD_APPLICATION_ID", "app")
    monkeypatch.setenv("CAYU_CLOUD_API_URL", "https://cloud.example")
    monkeypatch.setenv("CAYU_CLOUD_SANDBOX_TOKEN", "example")
    cloud = sandbox_host()
    monkeypatch.delenv("CAYU_CLOUD_APPLICATION_ID")
    local = sandbox_host()
    assert cloud.upstream is not None and local.upstream is None
    assert cloud.ca_path != local.ca_path


def test_what_there_was_no_time_to_read_is_named():
    trail = Trail([event("CreateVolume", "vol-1")])
    kept, unread = collect.changes(trail, {collect.EC2_OTHER}, SETTLED, deadline=0)
    assert kept == [] and unread == list(collect.CAUSES[collect.EC2_OTHER])


def test_the_saving_is_the_one_left_after_the_accounts_discounts():
    item = {
        "savingsOpportunity": {"estimatedMonthlySavings": {"value": 100.0}},
        "savingsOpportunityAfterDiscounts": {"estimatedMonthlySavings": {"value": 60.0}},
    }
    assert collect.savings(item) == "60.0"
    assert collect.savings({}) == "0"


def test_only_snapshots_that_nothing_uses_are_leftovers():
    def snapshot(id, volume, **more):
        return {"SnapshotId": id, "VolumeId": volume, "VolumeSize": 8, "StartTime": datetime(2025, 1, 1, tzinfo=UTC), **more}

    class Ec2:
        def describe_volumes(self, **_):
            return {"Volumes": [{"VolumeId": "vol-live"}]}

        def describe_images(self, **request):
            assert request["IncludeDisabled"]  # A disabled image still needs its snapshots.
            return {"Images": [{"BlockDeviceMappings": [{"Ebs": {"SnapshotId": "snap-image"}}, {"VirtualName": "ephemeral0"}]}]}

        def describe_snapshots(self, **_):
            return {"Snapshots": [
                snapshot("snap-orphan", "vol-gone"),
                snapshot("snap-live", "vol-live"),
                snapshot("snap-image", "vol-gone"),
                snapshot("snap-copied", "vol-ffffffff"),
                snapshot("snap-backup", "vol-gone", Tags=[{"Key": "aws:backup:source-resource", "Value": "x"}]),
            ]}  # fmt: skip

    assert [s["resource"] for s in collect.snapshots(Ec2(), "us-east-1", "1")] == ["snap-orphan"]


def test_the_policy_only_reads():
    assert all(re.match(r"[\w-]+:(Get|List|Describe|Lookup)", action) for action in READ_ONLY["Statement"][0]["Action"])


@pytest.mark.parametrize("own, asked", [("eu-west-1", "eu-west-1"), (None, collect.BILLING_REGION)])
def test_the_role_is_asked_for_in_the_logins_own_region(monkeypatch, own, asked):
    """A company may allow only that one. With none set, boto3 would ask the global address."""

    class Session:
        region_name = own

        def client(self, name, region_name):
            assert (name, region_name) == ("sts", asked)
            keys = {"AccessKeyId": "a", "SecretAccessKey": "b", "SessionToken": "c"}
            return SimpleNamespace(assume_role=lambda **request: {"Credentials": keys})

    monkeypatch.setattr("boto3.Session", Session)
    assert "session_token" in credentials(AwsSettings(regions=("us-east-1",), role_arn="role"))


def test_a_role_session_can_only_read_whatever_the_role_allows(monkeypatch):
    asked = {}

    class Sts:
        def assume_role(self, **request):
            asked.update(request)
            return {"Credentials": {"AccessKeyId": "a", "SecretAccessKey": "b", "SessionToken": "c"}}

    monkeypatch.setattr("boto3.Session", lambda: SimpleNamespace(region_name=None, client=lambda name, region_name: Sts()))
    credentials(AwsSettings(regions=("us-east-1",), role_arn="role", external_id="example-id"))
    assert json.loads(asked["Policy"]) == READ_ONLY
    # AWS refuses a longer session policy.
    assert len(asked["Policy"]) <= 2048
    assert asked["ExternalId"] == "example-id"


def test_the_sandbox_gets_boto3_with_only_the_services_it_reads():
    packed = tarfile.open(fileobj=io.BytesIO(base64.b64decode(_library()))).getnames()
    services = {name.split("/")[2] for name in packed if name.startswith("botocore/data/") and name.count("/") > 2}
    assert services == {*REGIONAL, *GLOBAL}
    assert "boto3/session.py" in packed and not [name for name in packed if name.startswith(("/", ".."))]


def test_boto3_goes_in_pieces_the_sandbox_accepts():
    runner = SimpleNamespace(max_exec_stdin_bytes=1024 * 1024, exec=AsyncMock(return_value=SimpleNamespace(exit_code=0)))
    asyncio.run(_send_library(runner))
    *pieces, unpack = [call.kwargs["stdin"] for call in runner.exec.await_args_list]
    assert len(pieces) > 1 and max(map(len, pieces)) <= runner.max_exec_stdin_bytes
    assert "".join(pieces) == _library() and unpack is None


def test_a_script_is_refused_without_the_role():
    with pytest.raises(AwsReadFailed, match="FINOPS_ROLE_ARN"):
        asyncio.run(run_script(AwsSettings(regions=("us-east-1",)), "print(1)"))


def test_output_the_sandbox_cut_is_never_taken_as_the_whole_answer(monkeypatch):
    @asynccontextmanager
    async def cut(settings, host):
        yield SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(exit_code=0, stdout="i-1\ni-2", stderr="", stdout_truncated=True)))

    monkeypatch.setattr("integrations.aws.aws_sandbox", cut)
    settings = AwsSettings(regions=("us-east-1",), role_arn="role")
    worked, output = asyncio.run(run_script(settings, "print(1)"))
    assert not worked and "cut" in output and "i-1" not in output
    with pytest.raises(AwsReadFailed, match="cut short"):
        asyncio.run(read_account(settings, date(2026, 1, 2)))


def test_the_role_template_grants_the_read_only_policy_and_nothing_else():
    resources = json.loads((AWS / "role.json").read_text())["Resources"]
    assert [p["PolicyDocument"] for p in resources["Role"]["Properties"]["Policies"]] == [READ_ONLY]
    assert "ManagedPolicyArns" not in resources["Role"]["Properties"]
    [allowed] = resources["UserMayUseTheRole"]["Properties"]["PolicyDocument"]["Statement"]
    assert allowed["Action"] == "sts:AssumeRole"
