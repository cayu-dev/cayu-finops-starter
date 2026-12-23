"""Keeps every test on made-up data, whatever this machine's environment says, and what the tests share."""

import os
from dataclasses import replace
from datetime import date, timedelta

import pytest
from cayu.approvals import HumanReviewContext, ToolApprovalRequest
from cayu.connectors.github.testing import FakeGitHub
from cayu.evals import ScriptedModelProvider
from cayu.providers import ModelStreamEvent
from cayu.sessions import InMemorySessionStore
from cayu.tasks import InMemoryTaskStore

from app import build_app
from domain import changes, never_suggest
from operations import tasks
from tools import approved_saving

REPOSITORY = "example/infra"


@pytest.fixture(autouse=True)
def nothing_configured(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("FINOPS_", "AWS_", "CAYU_CONNECTIONS_")) or name in ("GITHUB_TOKEN", "CAYU_PROVIDER"):
            monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def the_templates_choices(monkeypatch):
    choose(monkeypatch)


def choose(monkeypatch):
    """The tests' own values for what everyone is told to change, so that changing one breaks no test."""

    monkeypatch.setattr(tasks, "SCHEDULE", "0 7 * * *")
    monkeypatch.setattr(tasks, "TIMEZONE", "UTC")
    monkeypatch.setattr(changes, "PERIOD_DAYS", 1)
    monkeypatch.setattr(changes, "HISTORY_DAYS", 14)
    monkeypatch.setattr(changes, "WORTH_MENTIONING", 0)
    monkeypatch.setattr(never_suggest, "NEVER_SUGGEST", {"i-sample-standby": "It is idle on purpose."})
    monkeypatch.setattr(never_suggest, "NEVER_TAGGED", {("keep", "yes"): "Kept."})


@pytest.fixture
def github(monkeypatch, nothing_configured):
    """A stand-in GitHub with one repository, set as the place for issues, and an AWS where nothing has a tag."""

    async def untagged(settings, resources):
        return tuple(replace(resource, tags={}) for resource in resources)

    fake = FakeGitHub()
    fake.add_repository(REPOSITORY)
    monkeypatch.setenv("FINOPS_GITHUB_REPOSITORY", REPOSITORY)
    monkeypatch.setattr(approved_saving, "github_client", fake.client)
    monkeypatch.setattr(approved_saving, "tags_now", untagged)
    return fake


def an_account():
    """A small account as if read from a real one, for tests of what stays when `sample/account.py` is
    replaced: one service costs more on the last day, and two servers are idle."""

    last = date(2026, 1, 20)
    days = [last - timedelta(days=back) for back in range(changes.HISTORY_DAYS + changes.PERIOD_DAYS)]
    empty = ("oversized", "unused_addresses", "orphan_snapshots", "plans", "events", "gaps")
    return {name: [] for name in empty} | {
        "real": True, "id": "an-account", "name": "An account", "read_at": "2026-01-22T07:00:00+00:00", "settled": last.isoformat(),
        "costs": [
            {"day": day.isoformat(), "service": "A service", "usage": "Hours", "amount": "9" if day == last else "1", "quantity": "1"}
            for day in days
        ],
        "idle": [
            {"resource": f"i-idle-{number}", "arn": f"arn:aws:ec2:us-east-1:an-account:instance/i-idle-{number}", "kind": "EC2Instance", "region": "us-east-1", "finding": "Idle",
             "monthly_savings": f"{10 - number}", "lookback_days": 14, "tags": {}}
            for number in (1, 2)
        ],
    }  # fmt: skip


def an_app(replies=1, session_store=None, task_store=None, provider=None):
    reply = [ModelStreamEvent.text_delta("In words."), ModelStreamEvent.completed({"finish_reason": "stop"})]
    provider = provider or ScriptedModelProvider([reply] * replies)
    app = build_app(
        provider=provider,
        session_store=session_store or InMemorySessionStore(),
        task_store=task_store or InMemoryTaskStore(),
    )
    return app, provider


async def closing(app, work):
    async with app:
        return await work


async def shown(app, saving):
    """What a person sees in the Inbox before they decide."""

    reader = HumanReviewContext(recipient="person", purpose="approvals")
    return await app.inspect_human_review(saving["proposal"]["session_id"], context=reader)


async def decide(app, saving, decision, reason=None):
    waiting = await app.read_tool_call_proposal(saving["proposal"]["session_id"])
    request = ToolApprovalRequest(
        session_id=waiting.session_id, approval_id=waiting.approval_id,
        tool_round_id=waiting.tool_round_id, tool_call_id=waiting.tool_call_id,
        decision=decision, reason=reason, review_reference=(await shown(app, saving)).reference,
    )  # fmt: skip
    async for _ in app.resolve_tool_approval(request):
        pass
