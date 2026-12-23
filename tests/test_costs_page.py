"""The Costs page's routes."""

import asyncio

import pytest
from cayu.tasks import TaskCreate, TaskQuery, complete_managed_task
from fastapi import FastAPI
from fastapi.testclient import TestClient

from integrations.http import build_router
from operations import tasks
from operations.reports import DAILY
from operations.tasks import handle_daily
from tests.conftest import REPOSITORY, an_account, an_app
from tests.test_web_app import LOOPBACK, _signed_in


@pytest.fixture
def page(github, monkeypatch):
    async def read(settings, checked_on):
        return an_account()

    monkeypatch.setenv("FINOPS_REGIONS", "us-east-1")
    monkeypatch.setattr(tasks, "read_account", read)
    app, _ = an_app()

    def client(role="admin"):
        web = FastAPI()
        web.include_router(build_router(app, development=False, auth=_signed_in(role)))
        return TestClient(web, **LOOPBACK)

    return app, client


def test_check_now_queues_one_check_and_its_report_is_shown(page):
    app, client = page
    web = client()
    assert web.get("/app/costs").json()["report"] is None
    first = web.post("/app/costs/check").json()["task_id"]
    assert web.post("/app/costs/check").json()["task_id"] == first
    assert web.get("/app/costs").json()["checking"]

    async def work():
        task = await app.task_store.claim_task("w")
        await handle_daily(app, task, "w")

    asyncio.run(work())
    shown = web.get("/app/costs").json()
    assert not shown["checking"] and shown["problem"] is None
    assert not shown["report"]["sample"] and shown["report"]["destination"] == REPOSITORY
    assert {s["proposal"]["status"] for s in shown["report"]["savings"]} == {"pending_approval"}


def test_only_someone_who_may_change_things_can_start_a_check(page):
    _, client = page
    assert client("viewer").post("/app/costs/check").status_code == 403
    assert client("nobody").get("/app/costs").status_code == 401


def test_the_next_scheduled_check_does_not_look_like_a_running_one(page):
    app, client = page
    asyncio.run(app.create_task(TaskCreate(task_id="finops-daily@later", type=DAILY)))
    assert not client().get("/app/costs").json()["checking"]


@pytest.mark.parametrize("looks", range(1, 5))  # A click looks four times before it queues a check.
def test_clicks_at_the_same_moment_queue_one_check(page, monkeypatch, looks):
    app, client = page
    web = client()
    list_tasks, seen = app.task_store.list_tasks, []

    async def someone_else_clicks_in_between(query):
        found = await list_tasks(query)
        seen.append(query)
        if len(seen) == looks:
            await app.create_task(TaskCreate(task_id="finops-now-1", type=DAILY))
        return found

    monkeypatch.setattr(app.task_store, "list_tasks", someone_else_clicks_in_between)
    assert web.post("/app/costs/check").json()["task_id"] == "finops-now-1"
    assert len(seen) >= looks
    assert len(asyncio.run(list_tasks(TaskQuery(type=DAILY)))) == 1


def test_a_report_of_an_older_shape_counts_as_none(page):
    """People change the report while they make this theirs. An old one must not break the page or the agent."""

    app, client = page

    async def an_old_one():
        await app.create_task(TaskCreate(task_id="old", type=DAILY))
        task = await app.task_store.claim_task("w", TaskQuery(type=DAILY))
        await complete_managed_task(app.task_store, task, "w", {"day": "2026-01-01", "savings": [{"id": "old"}]})

    asyncio.run(an_old_one())
    assert client().get("/app/costs").json() == {"report": None, "checking": False, "problem": None}


def test_a_failed_check_says_why_and_the_last_report_stays(page):
    app, client = page
    web = client()

    async def work(fail):
        task_id = web.post("/app/costs/check").json()["task_id"]
        task = await app.task_store.claim_task("w")
        assert task.id == task_id
        if fail:
            await app.task_store.fail_task(
                task_id, {"error": "AwsReadFailed", "message": "AWS said no."}, worker_id="w",
                lease_expires_at=task.lease_expires_at, claim_generation=task.claim_generation,
            )  # fmt: skip
        else:
            await handle_daily(app, task, "w")

    asyncio.run(work(fail=False))
    asyncio.run(work(fail=True))
    shown = web.get("/app/costs").json()
    assert shown["problem"] == "AWS said no." and shown["report"] is not None
