"""What moved and what could be saved, on the made-up account."""

import json
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from domain import changes, never_suggest
from domain.account import parse_account
from domain.changes import daily_totals, find_changes, usual_month
from domain.money import HOURS_PER_MONTH, HOURS_PER_TERM_YEAR, money, per_month
from domain.report import build_report
from domain.savings import COMMITMENT, IDLE, KINDS, LEFTOVER, OVERSIZED, find_left_out, find_savings, saving_from
from sample.account import SETTLED, sample_account

ACCOUNT = parse_account(sample_account())


def test_the_new_gateway_is_the_only_change_and_its_cause_is_beside_it():
    [change] = find_changes(ACCOUNT)
    assert change.service == "EC2 - Other"
    gateway = sum(c.amount for c in ACCOUNT.costs if "NatGateway" in c.usage)
    assert gateway and change.cost == change.usual + gateway
    assert [name for name, _ in change.usage] == ["NatGateway-Bytes", "NatGateway-Hours"]
    assert [a.name for a in change.activity] == ["CreateNatGateway"]
    assert not change.is_new


def test_repeated_events_are_one_line_and_other_services_events_are_left_out():
    made = replace(ACCOUNT.events[-1], name="CreateVolume")
    elsewhere = replace(made, service="CodeBuild", name="StartBuild")
    [change] = find_changes(replace(ACCOUNT, events=(*ACCOUNT.events, made, made, elsewhere)))
    assert [(a.name, a.count) for a in change.activity] == [("CreateNatGateway", 1), ("CreateVolume", 2)]


def test_a_usual_day_has_no_change():
    assert find_changes(ACCOUNT, SETTLED - timedelta(days=1)) == []


def test_steady_growth_is_not_news_once_a_size_is_chosen(monkeypatch):
    """Every day is a new high, by a cent more than the day before."""

    days = range(changes.HISTORY_DAYS + 1)
    line = replace(ACCOUNT.costs[0], service="Storage")

    def account(last):
        costs = [replace(line, day=SETTLED - timedelta(days=back), amount=Decimal(100 - back) / 50) for back in days]
        return replace(ACCOUNT, costs=(replace(costs[0], amount=costs[0].amount + last), *costs[1:]))

    assert find_changes(account(last=0))  # None is chosen in the template, so everything counts.
    monkeypatch.setattr(changes, "WORTH_MENTIONING", 5)
    assert find_changes(account(last=0)) == []
    [jump] = find_changes(account(last=1))
    assert jump.monthly > 5
    [drop] = find_changes(account(last=-2))
    assert drop.monthly < 0


def test_a_week_finds_a_jump_that_was_over_before_its_last_day(monkeypatch):
    """`recipes/weekly.md`."""

    line = replace(ACCOUNT.costs[0], service="Storage")
    costs = tuple(replace(line, day=SETTLED - timedelta(days=back), amount=Decimal(8 if back in (3, 4) else 1)) for back in range(35))
    account = replace(ACCOUNT, costs=costs)
    monkeypatch.setattr(changes, "PERIOD_DAYS", 1)
    monkeypatch.setattr(changes, "HISTORY_DAYS", 14)
    assert find_changes(account) == []
    monkeypatch.setattr(changes, "PERIOD_DAYS", 7)
    monkeypatch.setattr(changes, "HISTORY_DAYS", 28)
    [jump] = find_changes(account)
    assert (jump.usual, jump.cost) == (7, 21) and jump.monthly == per_month(Decimal(2))
    assert usual_month(account) == per_month(Decimal(1))
    # A day less and there aren't four whole weeks to compare with.
    assert find_changes(replace(account, costs=costs[:-1])) == []


def test_a_day_that_has_not_settled_has_no_changes():
    assert find_changes(ACCOUNT, SETTLED + timedelta(days=1)) == []


def test_a_last_day_without_any_costs_is_missing_and_not_a_drop():
    late = replace(ACCOUNT, costs=tuple(c for c in ACCOUNT.costs if c.day != SETTLED))
    report = build_report(late)
    assert report["changes"] == [] and not report["compared"] and report["month"] is None
    assert report["gaps"] == [f"costs of {SETTLED}: there are none yet, so nothing was compared"]
    # Costs that couldn't be read at all have a gap of their own.
    assert build_report(replace(ACCOUNT, costs=(), gaps=("costs: AccessDenied",)))["gaps"] == ["costs: AccessDenied"]


def test_a_change_made_of_many_small_charges_still_names_them():
    small = tuple(replace(ACCOUNT.costs[0], day=SETTLED, service="New", usage=u, amount=Decimal("0.008")) for u in "AB")
    new = next(c for c in find_changes(replace(ACCOUNT, costs=(*ACCOUNT.costs, *small))) if c.service == "New")
    assert {name for name, _ in new.usage} == {"A", "B"}


def test_too_little_history_finds_nothing():
    recent = tuple(c for c in ACCOUNT.costs if c.day > SETTLED - timedelta(days=changes.HISTORY_DAYS))
    assert find_changes(replace(ACCOUNT, costs=recent)) == []


def test_a_service_that_stops_and_one_that_starts_are_both_changes():
    kept = tuple(c for c in ACCOUNT.costs if not (c.day == SETTLED and "Relational" in c.service))
    gone = next(c for c in find_changes(replace(ACCOUNT, costs=kept)) if "Relational" in c.service)
    assert gone.cost == 0 and gone.monthly < 0
    first = replace(ACCOUNT.costs[0], day=SETTLED, service="Amazon SageMaker")
    new = next(c for c in find_changes(replace(ACCOUNT, costs=(*ACCOUNT.costs, first))) if "SageMaker" in c.service)
    assert new.is_new


def test_totals_add_up_to_the_bill():
    assert sum(daily_totals(ACCOUNT).values()) == sum(c.amount for c in ACCOUNT.costs)


def test_every_kind_of_waste_is_found_largest_first():
    savings = find_savings(ACCOUNT)
    assert [s.kind for s in savings] == [OVERSIZED, IDLE, COMMITMENT, LEFTOVER, LEFTOVER, LEFTOVER]
    assert all(s.evidence and s.risk and s.basis for s in savings)
    assert len({s.id for s in savings}) == len(savings)
    by_id = {s.id: s for s in savings}
    [address] = [c for c in ACCOUNT.costs if c.day == SETTLED and "IdleAddress" in c.usage]
    assert by_id[f"address:{ACCOUNT.unused_addresses[0].arn}"].high == address.amount / address.quantity * HOURS_PER_MONTH
    [stored] = [c for c in ACCOUNT.costs if c.day == SETTLED and "SnapshotUsage" in c.usage]
    most = stored.amount / stored.quantity * ACCOUNT.orphan_snapshots[0].size_gb
    assert by_id[f"snapshot:{ACCOUNT.orphan_snapshots[0].resource.arn}"].estimate == f"up to {money(most)} a month"


def test_an_idle_resource_is_never_also_resized():
    idle = ACCOUNT.idle[0].resource
    both = replace(ACCOUNT, oversized=(replace(ACCOUNT.oversized[0], resource=idle),))
    assert not [s for s in find_savings(both) if s.kind == OVERSIZED]
    namesake = replace(ACCOUNT.oversized[0], resource=replace(idle, region="eu-west-1", arn="another"))
    assert [s for s in find_savings(replace(ACCOUNT, oversized=(namesake,))) if s.kind == OVERSIZED]


def test_savings_in_two_accounts_or_regions_never_share_an_id():
    def moved(account, region):
        text = json.dumps(sample_account()).replace("us-east-1:velomarrow", f"{region}:{account}")
        return find_savings(parse_account(json.loads(text) | {"id": account}))

    places = [("one", "us-east-1"), ("two", "us-east-1"), ("one", "eu-west-1")]
    ids = [{s.id for s in moved(*place) if s.kind != COMMITMENT} for place in places]
    assert len(set.union(*ids)) == sum(map(len, ids))
    # A Savings Plan is for a whole account.
    plans = [{s.id for s in moved(*place) if s.kind == COMMITMENT} for place in places]
    assert plans[0] == plans[2] != plans[1]


def test_without_a_price_paid_the_saving_says_so():
    unpriced = replace(ACCOUNT, costs=tuple(c for c in ACCOUNT.costs if "IPv4" not in c.usage))
    last = find_savings(unpriced)[-1]
    assert (last.id, last.estimate) == (f"address:{ACCOUNT.unused_addresses[0].arn}", "not priced")


def test_a_credit_is_not_a_price():
    credit = replace(ACCOUNT.costs[0], usage="EBS:SnapshotUsage", amount=Decimal("-0.50"), quantity=Decimal(10))
    only = tuple(c for c in ACCOUNT.costs if "Snapshot" not in c.usage)
    found = {s.id: s for s in find_savings(replace(ACCOUNT, costs=(*only, credit)))}
    assert found[f"snapshot:{ACCOUNT.orphan_snapshots[0].resource.arn}"].estimate == "not priced"


def test_a_savings_plan_says_what_it_commits_to():
    plan = next(s for s in find_savings(ACCOUNT) if s.kind == COMMITMENT)
    assert "can't be cancelled" in plan.risk
    [bought] = ACCOUNT.plans
    assert dict(plan.evidence)["Total committed"] == money(bought.hourly_commitment * HOURS_PER_TERM_YEAR * bought.term_years)


def test_what_must_never_be_suggested_is_left_out_and_says_why():
    left_out = {saving.resources[0].name: why for saving, why in find_left_out(ACCOUNT)}
    assert "on purpose" in left_out["i-sample-standby"] and left_out["vol-sample-ledger"] == "Kept."
    assert not {*left_out} & {s.resources[0].name for s in find_savings(ACCOUNT)}


def _tagged(tags):
    return replace(ACCOUNT.idle[0], resource=replace(ACCOUNT.idle[0].resource, tags=tags))


def test_a_rule_covers_everything_an_action_touches():
    saving = find_savings(ACCOUNT)[0]
    also = replace(saving.resources[0], name="vol-1", arn="another", what="EBSVolume")
    for more, why in ((also, None), (replace(also, tags={"keep": "yes"}), "Kept."), (replace(also, tags=None), "couldn't be read")):
        said = never_suggest.why_never(replace(saving, resources=(*saving.resources, more)))
        assert said == why or why in said
    # Deleting an idle server deletes disks that nobody looked at, and a group's servers aren't read.
    assert all("delete" not in s.title.lower() for s in find_savings(ACCOUNT) if s.kind == IDLE and s.resources[0].what == "EC2Instance")
    group = replace(saving.resources[0], what="AutoScalingGroup")
    assert "group" in never_suggest.why_never(replace(saving, resources=(group,)))


@pytest.mark.parametrize("what", never_suggest.TAKES_OTHERS)
def test_an_idle_resource_that_takes_others_along_is_left_out(what):
    """An untagged cluster may hold a database tagged `keep=yes`, and nobody looked."""

    idle = _tagged({})
    account = replace(ACCOUNT, idle=(replace(idle, resource=replace(idle.resource, what=what)),), oversized=())
    assert IDLE not in {s.kind for s in find_savings(account)}
    [why] = [why for saving, why in find_left_out(account) if saving.kind == IDLE]
    assert why == never_suggest.TAKES_OTHERS[what]


def test_every_other_idle_kind_is_suggested():
    idle = _tagged({})
    for what in {*KINDS} - {*never_suggest.TAKES_OTHERS}:
        account = replace(ACCOUNT, idle=(replace(idle, resource=replace(idle.resource, what=what)),))
        assert IDLE in {s.kind for s in find_savings(account)}


def test_a_saving_read_back_from_a_report_is_the_same_to_the_rules():
    report = json.loads(json.dumps(build_report(ACCOUNT)))
    for saving, data in zip(find_savings(ACCOUNT), report["savings"], strict=True):
        assert saving_from(data, saving.resources) == saving


@pytest.mark.parametrize("tags, suggested", [({}, True), ({"Keep": "YES"}, False), ({"keep": "no"}, True), (None, False)])
def test_a_tag_can_forbid_it_and_unknown_tags_do(tags, suggested):
    account = replace(ACCOUNT, idle=(_tagged(tags),))
    assert bool([s for s in find_savings(account) if s.kind == IDLE]) is suggested


def test_unknown_tags_forbid_nothing_when_no_tag_does(monkeypatch):
    monkeypatch.setattr(never_suggest, "NEVER_TAGGED", {})
    account = replace(ACCOUNT, idle=(_tagged(None),))
    assert [s for s in find_savings(account) if s.kind == IDLE]


def test_a_snapshot_can_be_named_the_way_aws_writes_it(monkeypatch):
    """AWS writes its ARN without the account number. Ours has one, to tell accounts apart."""

    saving = find_savings(ACCOUNT)[0]
    snapshot = replace(saving.resources[0], what="Snapshot", name="snap-1", arn="arn:aws:ec2:us-east-1:an-account:snapshot/snap-1", tags={})
    for written, why in {"snap-1": "Ours.", "snap-10": None}.items():
        monkeypatch.setattr(never_suggest, "NEVER_SUGGEST", {f"arn:aws:ec2:us-east-1::snapshot/{written}": "Ours."})
        assert never_suggest.why_never(replace(saving, resources=(snapshot,))) == why


def test_a_whole_kind_of_saving_can_be_left_out(monkeypatch):
    monkeypatch.setattr(never_suggest, "NEVER_SUGGEST", {COMMITMENT: "We don't sign up for a year."})
    assert COMMITMENT not in {s.kind for s in find_savings(ACCOUNT)}
    assert "We don't sign up for a year." in [why for _, why in find_left_out(ACCOUNT)]


def test_the_report_says_what_the_changes_come_to():
    report = build_report(ACCOUNT)
    [change], usual = find_changes(ACCOUNT), usual_month(ACCOUNT)
    assert report["month"] == {"usual": money(usual), "change": money(change.monthly), "if_it_lasts": money(usual + change.monthly)}
    [change] = report["changes"]
    assert (change["title"], change["activity"][0]["words"]) == ("Network gateways, disks and snapshots", "create NAT gateway")


def test_without_enough_history_nothing_is_said_about_a_month():
    recent = tuple(c for c in ACCOUNT.costs if c.day > SETTLED - timedelta(days=changes.HISTORY_DAYS))
    assert build_report(replace(ACCOUNT, costs=recent))["month"] is None
