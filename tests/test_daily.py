"""One report: when the model is asked, what it is offered, and what stands without it."""

import asyncio
import re

import pytest
from cayu.sessions import InMemorySessionStore
from cayu.tasks import InMemoryTaskStore, TaskCreate

from app import build_app
from domain.account import parse_account
from domain.report import build_report
from operations import tasks
from operations.daily import run_daily
from operations.tasks import DAILY, ensure_schedule
from sample.account import EXPLANATION, sample_account
from tests.conftest import an_account, an_app, closing
from tools.costs import ReadCostReport


def test_changed_figures_are_explained_again():
    app, provider = an_app(replies=2)
    data = an_account()

    async def exercise():
        async with app:
            await run_daily(app, data)
            data["costs"][0]["amount"] = "100"
            await run_daily(app, data)

    asyncio.run(exercise())
    assert len(provider.requests) == 2


def test_guidance_edited_before_a_restart_is_explained_again_after_it(monkeypatch):
    """The app that runs still tells the model the old guidance, so its answer isn't kept as one to the new."""

    stores = {"session_store": InMemorySessionStore(), "task_store": InMemoryTaskStore()}
    monkeypatch.setattr("agents.registration.system_prompt", lambda: "Old guidance.")
    before, old = an_app(**stores)
    monkeypatch.setattr("agents.registration.system_prompt", lambda: "New guidance.")
    asyncio.run(closing(before, run_daily(before, an_account())))
    after, new = an_app(**stores)
    asyncio.run(closing(after, run_daily(after, an_account())))
    assert len(old.requests) == len(new.requests) == 1


def test_a_quiet_day_calls_no_model():
    app, provider = an_app()
    quiet = an_account()
    quiet["costs"][0]["amount"] = "1"

    report = asyncio.run(closing(app, run_daily(app, quiet)))
    assert report["changes"] == [] and report["explanation"] is None and not provider.requests


def test_without_a_model_the_report_stands_and_says_why():
    app, _ = an_app(replies=0)

    report = asyncio.run(closing(app, run_daily(app, an_account())))
    assert report["changes"] and report["savings"]
    assert report["explanation"]["text"] is None
    assert len(report["explanation"]["problem"]) > len("No explanation: failed")


@pytest.mark.parametrize("role", [None, "role"])
def test_the_daily_explanation_is_offered_nothing_that_waits_for_a_person(monkeypatch, role):
    if role:
        monkeypatch.setenv("FINOPS_ROLE_ARN", role)
    app, provider = an_app()
    asyncio.run(closing(app, run_daily(app, an_account())))
    assert sorted(tool["name"] for tool in provider.requests[0].tools) == (["read_file", "run_aws_script"] if role else [])


def _without_a_model(data):
    app = build_app(session_store=InMemorySessionStore(), task_store=InMemoryTaskStore())
    return asyncio.run(closing(app, run_daily(app, data)))["explanation"]


def test_with_no_model_chosen_the_report_says_so_in_plain_words():
    explanation = _without_a_model(an_account())
    assert explanation["text"] is None and "No model is connected yet" in explanation["problem"]


def test_the_made_up_company_shows_an_example_and_says_who_wrote_it():
    explanation = _without_a_model(sample_account())
    assert explanation["text"] == EXPLANATION and "A person wrote this" in explanation["problem"]
    # Its figures are the report's.
    [change] = build_report(parse_account(sample_account()))["changes"]
    assert set(re.findall(r"\$[\d,.]*\d", EXPLANATION)) == {change["cost"], change["usual"], change["monthly"]}


def test_the_agent_answers_from_the_latest_report():
    app, _ = an_app()

    async def exercise():
        async with app:
            tool = ReadCostReport(app)
            before = await tool.run(None, {})
            await ensure_schedule(app)
            await app.create_task(TaskCreate(type=DAILY))
            await tasks.handle_daily(app, await app.task_store.claim_task("w"), "w")
            return before.content, (await tool.run(None, {})).content

    before, after = asyncio.run(exercise())
    assert "No check has finished" in before
    assert build_report(parse_account(sample_account()))["month"]["change"] in after
