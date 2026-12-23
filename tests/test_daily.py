"""One report: when the model is asked, what it is offered, and what stands without it."""

import asyncio
import re
import subprocess
import sys
from pathlib import Path

import pytest
from cayu.evals import ScriptedModelProvider
from cayu.providers import ModelStreamEvent
from cayu.runtime import ExecutionProfileBehaviorIdentity
from cayu.sessions import InMemorySessionStore
from cayu.storage import open_application_stores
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

ROOT = Path(__file__).parents[1]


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


class Flaky(ScriptedModelProvider):
    """Fails, is stopped or answers, as `turns` says. It calls itself the same in every process, as a real one does."""

    execution_profile_identity = ExecutionProfileBehaviorIdentity(name="flaky", behavior_version="1", implementation_version="1")

    def __init__(self, *turns):
        done = {"finish_reason": "stop"}
        script = {"ok": [ModelStreamEvent.text_delta("In words."), ModelStreamEvent.completed(done)],
                  "script": [ModelStreamEvent.tool_call(name="run_aws_script", arguments={"script": "1"}), ModelStreamEvent.completed({"finish_reason": "tool_calls"})]}  # fmt: skip
        super().__init__([script[turn] for turn in turns if turn in script])
        self.turns, self.stopped = turns, asyncio.Event()

    async def stream(self, request):
        turn = self.turns[len(self.requests)]
        if turn in ("fail", "stop"):
            self.requests.append(request)
            if turn == "stop":
                self.stopped.set()
                await asyncio.sleep(60)
            raise RuntimeError("The key is wrong.")
        async for event in super().stream(request):
            yield event


def _checks(*checks, stores=None):
    """One report for each check, each by a new worker with the same stores. None for one that was stopped."""

    stores = stores or {"session_store": InMemorySessionStore(), "task_store": InMemoryTaskStore()}

    async def check(turns):
        app, provider = an_app(**stores, provider=Flaky(*turns))
        async with app:
            running = asyncio.create_task(run_daily(app, an_account()))
            if "stop" in turns:
                await provider.stopped.wait()
                running.cancel()
                await asyncio.gather(running, return_exceptions=True)
                return None, provider
            return (await running)["explanation"], provider

    return [asyncio.run(check(turns)) for turns in checks]


def test_a_failed_explanation_is_tried_once_by_each_check_until_one_works():
    first, second, third, fourth = _checks(["fail"], ["fail"], ["ok"], [])
    for failed, provider in (first, second):
        assert failed["text"] is None and "The key is wrong." in failed["problem"] and len(provider.requests) == 1
    assert third[0] == fourth[0] == {"text": "In words.", "problem": None}
    assert not fourth[1].requests


@pytest.fixture
def scripts(monkeypatch):
    async def run_script(settings, script):
        return True, "What the script printed."

    monkeypatch.setenv("FINOPS_ROLE_ARN", "role")
    monkeypatch.setattr("tools.costs.run_script", run_script)


def test_an_explanation_that_was_cut_off_goes_on_where_it_stopped(scripts):
    _, (explained, provider), (again, idle) = _checks(["script", "stop"], ["ok"], [])
    assert explained == again == {"text": "In words.", "problem": None} and not idle.requests
    # It was given what the script had already found, and didn't have to look again.
    assert "What the script printed." in str(provider.requests[0].messages)


def test_one_that_was_cut_off_starts_again_when_the_agent_has_changed(scripts, monkeypatch):
    stores = {"session_store": InMemorySessionStore(), "task_store": InMemoryTaskStore()}
    _checks(["script", "stop"], stores=stores)
    monkeypatch.setattr(Flaky, "execution_profile_identity", ExecutionProfileBehaviorIdentity(name="other", behavior_version="1", implementation_version="1"))
    [(explained, provider), (again, idle)] = _checks(["ok"], [], stores=stores)
    assert explained == again == {"text": "In words.", "problem": None}
    assert len(provider.requests) == 1 and not idle.requests


def test_an_explanation_whose_worker_died_goes_on(scripts, tmp_path):
    """The process ends in the middle of an answer, with nothing told to anyone."""

    dies = """
import asyncio, os, sys
from pytest import MonkeyPatch
from cayu.storage import open_application_stores
from operations.daily import run_daily
from tests.conftest import an_account, an_app, choose
from tests.test_daily import Flaky
from tools import costs

async def run_script(settings, script):
    return True, "What the script printed."

class Dies(Flaky):
    async def stream(self, request):
        if len(self.requests) == 1:
            os._exit(9)
        async for event in super().stream(request):
            yield event

async def main():
    choose(MonkeyPatch())
    costs.run_script = run_script
    stores = open_application_stores(None, sqlite_path=sys.argv[1])
    app, _ = an_app(session_store=stores.session_store, task_store=stores.task_store, provider=Dies("script", "ok"))
    async with app:
        await run_daily(app, an_account())

asyncio.run(main())
"""
    database = tmp_path / "cayu.db"
    ended = subprocess.run([sys.executable, "-c", dies, str(database)], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert ended.returncode == 9, ended.stderr
    opened = open_application_stores(None, sqlite_path=database)
    [(explained, provider)] = _checks(["ok"], stores={"session_store": opened.session_store, "task_store": opened.task_store})
    assert explained == {"text": "In words.", "problem": None}
    assert "What the script printed." in str(provider.requests[0].messages)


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
