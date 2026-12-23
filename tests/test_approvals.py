"""Asking a person: nothing leaves before a yes, an answer is kept, and made-up data never leaves."""

import asyncio
from dataclasses import replace
from html import unescape

import pytest
from cayu.approvals import ToolApprovalDecision, ToolCallProposalStatus
from cayu.connections import ConnectionCallError
from cayu.server import AuthenticatedAccess, ServerConfig, create_server
from cayu.sessions import InMemorySessionStore
from cayu.tasks import InMemoryTaskStore
from fastapi.testclient import TestClient

from domain import never_suggest
from operations.daily import run_daily
from operations.reports import standing
from policies.review import shown as reviewed
from sample.account import sample_account
from tests.conftest import REPOSITORY, an_account, an_app, closing, decide, shown
from tests.test_web_app import _signed_in
from tools import approved_saving
from tools.registration import external_effect_tool_names


def test_nothing_is_filed_until_approved_and_an_answer_is_never_asked_for_again(github):
    app, provider = an_app()

    async def exercise():
        async with app:
            first = await run_daily(app, an_account())
            assert {s["proposal"]["status"] for s in first["savings"]} == {"pending_approval"}
            assert not github.repository(REPOSITORY).issues
            await decide(app, first["savings"][0], ToolApprovalDecision.APPROVE)
            await decide(app, first["savings"][1], ToolApprovalDecision.DENY, "It's our standby.")
            return first, await run_daily(app, an_account())

    first, second = asyncio.run(exercise())
    assert first["explanation"] == {"text": "In words.", "problem": None}
    assert len(provider.requests) == 1  # The second check of the same day calls no model.
    approved, denied = [s["proposal"] for s in second["savings"]]
    assert (approved["status"], denied["status"]) == ("completed", "denied")
    assert denied["reason"] == "It's our standby."
    [issue] = github.repository(REPOSITORY).issues.values()
    assert approved["url"].endswith(f"/{REPOSITORY}/issues/{issue.number}")
    assert first["savings"][0]["title"] in issue.title and first["savings"][0]["estimate"] in issue.body


def test_made_up_data_is_never_proposed(github):
    """With a repository set and no account connected, approving would open a real issue about nothing."""

    app, _ = an_app(replies=2)
    # A reader that forgets to say it read a real account is not trusted either.
    unmarked = {key: value for key, value in an_account().items() if key != "real"}

    async def exercise():
        async with app:
            return [await run_daily(app, data) for data in (sample_account(), unmarked)]

    for report in asyncio.run(exercise()):
        assert report["sample"] and report["destination"] is None
        assert report["savings"] and all(s["proposal"] is None for s in report["savings"])


def test_a_person_reads_and_approves_through_the_server(github):
    """As the Inbox does it, signed in. `cayu serve --dev` has nobody signed in, and refuses."""

    app, _ = an_app()
    server = create_server(app, config=ServerConfig(access=AuthenticatedAccess(dependency=_signed_in("admin"))))
    with TestClient(server) as inbox:
        saving = inbox.portal.call(run_daily, app, an_account())["savings"][0]
        session = saving["proposal"]["session_id"]
        review = inbox.get(f"/api/sessions/{session}/human-review", params={"purpose": app.human_review_purpose})
        assert review.status_code == 200 and saving["title"] in unescape(review.text)
        waiting = inbox.portal.call(app.read_tool_call_proposal, session)
        body = {name: getattr(waiting, name) for name in ("session_id", "approval_id", "tool_round_id", "tool_call_id")}
        assert not github.repository(REPOSITORY).issues
        answer = inbox.post("/api/tool-approvals/resolve", json={**body, "decision": "approve", "review_reference": review.json()["reference"]})
        assert answer.status_code == 200, answer.text
    assert len(github.repository(REPOSITORY).issues) == 1


def test_an_approval_that_could_not_open_its_issue_is_asked_again(github, monkeypatch):
    app, _ = an_app()

    async def exercise():
        async with app:
            first = await run_daily(app, an_account())
            monkeypatch.setattr(approved_saving, "github_client", lambda: None)  # Gone when the approval comes.
            await decide(app, first["savings"][0], ToolApprovalDecision.APPROVE)
            unconnected = await run_daily(app, an_account())
            monkeypatch.setattr(approved_saving, "github_client", github.client)
            return first, unconnected, await run_daily(app, an_account())

    first, unconnected, again = asyncio.run(exercise())
    assert unconnected["destination_problem"] and unconnected["savings"][0]["proposal"] is None
    asked = again["savings"][0]["proposal"]
    assert asked["status"] == "pending_approval"
    assert asked["session_id"] == first["savings"][0]["proposal"]["session_id"] + "-2"


def test_an_issue_still_being_opened_is_not_asked_for_again(github, monkeypatch):
    app, _ = an_app()
    write = approved_saving.file_issue_once

    async def exercise():
        started, release = asyncio.Event(), asyncio.Event()

        async def slow(*args, **options):
            started.set()
            await release.wait()
            return await write(*args, **options)

        monkeypatch.setattr(approved_saving, "file_issue_once", slow)
        async with app:
            saving = (await run_daily(app, an_account()))["savings"][0]
            approving = asyncio.create_task(decide(app, saving, ToolApprovalDecision.APPROVE))
            await started.wait()
            during = (await run_daily(app, an_account()))["savings"][0]
            release.set()
            await approving
            return saving, during

    saving, during = asyncio.run(exercise())
    assert during["proposal"]["session_id"] == saving["proposal"]["session_id"]


def test_a_cloud_agent_with_no_github_connected_asks_for_nothing(monkeypatch):
    async def refused(self):
        raise ConnectionCallError("no connection", code="connection_unbound")

    # On Cayu Cloud a client can always be made; only a call shows that GitHub isn't connected.
    monkeypatch.setenv("CAYU_CONNECTIONS_URL", "https://broker.example")
    monkeypatch.setenv("CAYU_CONNECTIONS_TOKEN", "example")
    monkeypatch.setattr("cayu.connectors.github.GitHubClient.login", refused)
    assert "isn't connected" in asyncio.run(approved_saving.problem())


def test_the_person_sees_everything_that_leaves(github):
    app, _ = an_app()

    async def exercise():
        async with app:
            saving = (await run_daily(app, an_account()))["savings"][0]
            view = await shown(app, saving)
            return saving, unescape(" ".join(field.text for field in view.fields))

    saving, seen = asyncio.run(exercise())
    assert REPOSITORY in seen and saving["title"] in seen and saving["risk"] in seen


def test_a_question_from_an_earlier_version_is_asked_again(github, monkeypatch):
    stores = {"session_store": InMemorySessionStore(), "task_store": InMemoryTaskStore()}

    async def check():
        app, _ = an_app(**stores)
        async with app:
            return (await run_daily(app, an_account()))["savings"][0]["proposal"]

    before = asyncio.run(check())
    monkeypatch.setenv("FINOPS_ROLE_ARN", "role")  # Adds the script tool, so this is another agent to Cayu.
    after = asyncio.run(check())
    assert after == {**before, "session_id": before["session_id"] + "-2"}


def _oversized(size="m5.large", **changed):
    """An account where one server could be smaller, and nothing else can be saved."""

    data = an_account()
    server = {**data["idle"][0], "resource": "i-web", "arn": "arn:aws:ec2:us-east-1:an-account:instance/i-web", "current": "m5.xlarge"}
    data["oversized"] = [{**server, "options": [{"name": size, "monthly_savings": "10", "performance_risk": "1"}], **changed}]
    return {**data, "idle": []}


async def _status(app, saving):
    return (await app.read_tool_call_proposal(saving["proposal"]["session_id"])).status


def _named(monkeypatch):
    monkeypatch.setattr(never_suggest, "NEVER_SUGGEST", {"i-web": "Ours."})


@pytest.mark.parametrize(
    "later, asked_now",
    [
        # The advice differs from what was asked, as it does on some days: protection covers the old question too.
        (_oversized("m5.2xlarge", tags={"keep": "yes"}), 0),
        (_oversized("m5.2xlarge", tags=None), 0),
        ("named", 0),
        ("made up", 0),
        # Another size, another region and another account are other questions. The old one is not left waiting.
        (_oversized("m5.2xlarge"), 1),
        (_oversized(region="eu-west-1", arn="arn:aws:ec2:eu-west-1:an-account:instance/i-web"), 1),
        (_oversized(arn="arn:aws:ec2:us-east-1:another:instance/i-web"), 1),
        (_oversized() | {"oversized": []}, 0),
    ],
    ids=["tagged", "tags unreadable", "named", "made up", "new size", "other region", "other account", "gone"],
)
def test_a_waiting_question_is_taken_back_when_the_check_no_longer_suggests_it(github, monkeypatch, later, asked_now):
    app, _ = an_app(replies=2)

    async def exercise():
        async with app:
            [asked] = (await run_daily(app, _oversized()))["savings"]
            assert await _status(app, asked) is ToolCallProposalStatus.PENDING_APPROVAL
            if later == "named":
                _named(monkeypatch)
            data = {"named": _oversized("m5.2xlarge"), "made up": _oversized() | {"real": False}}.get(later) if isinstance(later, str) else later
            report = await run_daily(app, data)
            new = [s for s in report["savings"] if s["proposal"]]
            assert all([await _status(app, s) is ToolCallProposalStatus.PENDING_APPROVAL for s in new])
            return await _status(app, asked), len(new)

    assert asyncio.run(exercise()) == (ToolCallProposalStatus.CLOSED, asked_now)


def test_a_question_taken_back_is_asked_again_when_the_reason_has_passed(github):
    app, _ = an_app()

    async def exercise():
        async with app:
            return [await run_daily(app, data) for data in (_oversized(), _oversized(tags=None), _oversized())]

    first, unreadable, again = asyncio.run(exercise())
    assert unreadable["savings"] == [] and "couldn't be read" in unreadable["left_out"][0]["why"]
    assert again["savings"][0]["proposal"]["status"] == "pending_approval"
    assert again["savings"][0]["proposal"]["session_id"] == first["savings"][0]["proposal"]["session_id"] + "-2"


def test_a_protected_namesake_in_another_region_changes_nothing(github):
    data = _oversized()
    namesake = {"region": "eu-west-1", "arn": "arn:aws:ec2:eu-west-1:an-account:instance/i-web", "tags": {"keep": "yes"}}
    data["oversized"].append(data["oversized"][0] | namesake)
    app, _ = an_app()

    async def exercise():
        async with app:
            report = await run_daily(app, data)
            return report, await _status(app, report["savings"][0])

    report, status = asyncio.run(exercise())
    assert len(report["savings"]) == len(report["left_out"]) == 1
    assert report["savings"][0]["id"] != report["left_out"][0]["id"]
    assert status is ToolCallProposalStatus.PENDING_APPROVAL


@pytest.mark.parametrize("tags, why", [({"keep": "yes"}, "Kept."), (None, "couldn't be read"), ("named", "Ours.")])
def test_an_approval_given_after_it_was_protected_sends_nothing_and_says_why(github, monkeypatch, tags, why):
    """The tag or the rule is newer than the question, and no check has run since."""

    app, _ = an_app()

    async def now(settings, resources):
        return tuple(replace(resource, tags={} if tags == "named" else tags) for resource in resources)

    async def exercise():
        async with app:
            [saving] = (await run_daily(app, _oversized()))["savings"]
            if tags == "named":
                _named(monkeypatch)
            monkeypatch.setattr(approved_saving, "tags_now", now)
            await decide(app, saving, ToolApprovalDecision.APPROVE)
            return standing(await app.read_tool_call_proposal(saving["proposal"]["session_id"]))

    stands = asyncio.run(exercise())
    assert stands["status"] == "failed" and stands["url"] is None
    assert stands["reason"].startswith("Not sent.") and why in stands["reason"]
    assert not github.repository(REPOSITORY).issues


@pytest.mark.parametrize("decision, status", [(ToolApprovalDecision.APPROVE, "completed"), (ToolApprovalDecision.DENY, "denied")])
def test_an_answer_outlives_a_check_that_leaves_it_out(github, decision, status):
    app, _ = an_app()

    async def exercise():
        async with app:
            [saving] = (await run_daily(app, _oversized()))["savings"]
            await decide(app, saving, decision)
            await run_daily(app, _oversized(tags={"keep": "yes"}))
            return saving, (await run_daily(app, _oversized()))["savings"][0]

    before, after = asyncio.run(exercise())
    assert after["proposal"]["status"] == status and after["proposal"]["session_id"] == before["proposal"]["session_id"]
    assert len(github.repository(REPOSITORY).issues) == (status == "completed")


def test_one_that_failed_to_send_is_not_asked_again_once_it_is_protected(github, monkeypatch):
    app, _ = an_app()

    async def exercise():
        async with app:
            [saving] = (await run_daily(app, _oversized()))["savings"]
            monkeypatch.setattr(approved_saving, "github_client", lambda: None)
            await decide(app, saving, ToolApprovalDecision.APPROVE)
            monkeypatch.setattr(approved_saving, "github_client", github.client)
            report = await run_daily(app, _oversized(tags={"keep": "yes"}))
            return report, await app.read_tool_call_proposal(saving["proposal"]["session_id"] + "-2")

    report, again = asyncio.run(exercise())
    assert report["savings"] == [] and again is None


def test_the_model_is_never_offered_the_tool_that_sends():
    app, provider = an_app()
    asyncio.run(closing(app, run_daily(app, an_account())))
    assert approved_saving.TOOL.spec.name not in str(provider.requests[0].tools)


def test_without_a_place_for_them_nothing_is_proposed():
    app, _ = an_app()
    report = asyncio.run(closing(app, run_daily(app, an_account())))
    assert not report["sample"] and report["savings"] and all(s["proposal"] is None for s in report["savings"])


def test_the_review_leaves_nothing_out():
    """For every tool only code proposes, so also for one you add."""

    app, _ = an_app()
    proposed = {tool.name: tool for tool in app.describe().agents[0].tools if getattr(tool, "offered_to_model", True) is False}
    arguments = reviewed()
    assert {*proposed} == {*arguments} == {*external_effect_tool_names()}
    for name, tool in proposed.items():
        assert {*tool.input_schema["properties"]} - {*arguments[name]} == {"saving"}, name


def test_cloud_is_told_which_connection_the_issue_needs():
    app, _ = an_app()
    [slot] = app.connection_slots()
    assert (slot.name, slot.connectors, {*slot.scopes}) == ("github", ("github-app",), {"issues:write", "metadata:read"})
