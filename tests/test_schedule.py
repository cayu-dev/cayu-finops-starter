"""When a check runs, and what happens when its worker dies."""

import asyncio
from datetime import UTC, date, datetime, timedelta

from cayu.tasks import InMemoryTaskStore, TaskCreate, TaskQuery, TaskRecurrence, TaskSeries, TaskStatus
from cayu.tasks.series import occurrence_request

from operations import tasks
from operations.tasks import DAILY, ensure_schedule
from tests.conftest import an_account, an_app


def test_a_check_whose_worker_died_is_done_again(monkeypatch):
    late = timedelta()
    store = InMemoryTaskStore(ownership_clock=lambda: datetime.now(UTC) + late)
    app, _ = an_app(task_store=store)
    monkeypatch.setattr(tasks, "worker_until_idle_requested", lambda: True)

    async def exercise():
        nonlocal late
        async with app:
            await store.create_task(TaskCreate(task_id="finops-now-1", type=DAILY, restartable=True))
            task = await store.claim_task("dead", TaskQuery(type=DAILY))
            await store.mark_claimed_task_execution_started(task.id, "dead", task.lease_expires_at)
            late = timedelta(minutes=10)
            ended = await tasks.run_worker(app, None)
            return await store.load_task(task.id), ended

    task, ended = asyncio.run(exercise())
    assert (task.status, task.restart_count) == (TaskStatus.COMPLETED, 1) and task.result["savings"]
    assert ended.next_available_at is not None, "The schedule goes on."


def test_a_late_check_judges_the_day_it_was_meant_for(monkeypatch):
    monkeypatch.setenv("FINOPS_ROLE_ARN", "role")
    asked = []

    async def read(settings, checked_on):
        asked.append((settings.regions, checked_on))
        return an_account()

    monkeypatch.setattr(tasks, "read_account", read)
    app, _ = an_app()

    async def exercise():
        async with app:
            due = TaskSeries(
                series_id=DAILY, task=TaskCreate(type=DAILY, input={"real": True}),
                recurrence=TaskRecurrence(every_seconds=86400, start_at=datetime(2026, 4, 10, 7, tzinfo=UTC)),
            )  # fmt: skip
            return await app.create_task(occurrence_request(due, due.recurrence.start_at))

    task = asyncio.run(exercise())
    settled = []
    monkeypatch.setattr(tasks, "complete_managed_task", lambda *args: _done(settled, args))
    app, _ = an_app()
    asyncio.run(tasks.handle_daily(app, task, "worker"))
    assert asked == [(("us-east-1",), date(2026, 4, 10))]


def test_a_check_queued_on_made_up_data_is_not_the_first_real_one(monkeypatch):
    """Otherwise connecting an account and starting the worker would run an overdue check at once."""

    late = timedelta()
    read = []

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + late

    monkeypatch.setattr(tasks, "datetime", Later)
    store = InMemoryTaskStore(ownership_clock=lambda: Later.now(UTC), clock=lambda: Later.now(UTC))

    async def an_overdue_check(settings, checked_on):
        read.append(checked_on)
        return an_account()

    monkeypatch.setattr(tasks, "read_account", an_overdue_check)
    monkeypatch.setattr(tasks, "worker_until_idle_requested", lambda: True)
    app, _ = an_app(task_store=store)

    async def exercise():
        nonlocal late
        async with app:
            await ensure_schedule(app)
            late = timedelta(days=2)
            monkeypatch.setenv("FINOPS_REGIONS", "us-east-1")
            await tasks.run_worker(app, None)
            first = (await store.load_task_series(DAILY)).series.task.input, list(read)
            late = timedelta(days=3)
            await tasks.run_worker(app, None)
            return first

    assert asyncio.run(exercise()) == ({"real": True}, [])
    assert len(read) == 1, "From then on the schedule reads the real account."


async def _done(settled, args):
    settled.append(args)


def test_the_schedule_is_saved_once_and_follows_its_constant(monkeypatch):
    app, _ = an_app()

    async def exercise():
        async with app:
            await ensure_schedule(app)
            first = await app.task_store.load_task_series(DAILY)
            await ensure_schedule(app)
            same = await app.task_store.load_task_series(DAILY)
            monkeypatch.setattr(tasks, "SCHEDULE", "0 9 * * MON")
            await ensure_schedule(app)
            return first, same, await app.task_store.load_task_series(DAILY)

    first, same, moved = asyncio.run(exercise())
    assert first.revision == same.revision < moved.revision
    assert moved.series.recurrence.cron == "0 9 * * MON"
