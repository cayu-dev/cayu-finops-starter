"""When the daily check runs, and what runs it.

`cayu worker finops` checks on the schedule in `configuration/finops.py`. The report is the
task's result, which the web page reads, so the agent needs no database of its own."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from cayu import CayuApp
from cayu.tasks import (
    Task,
    TaskCreate,
    TaskMisfirePolicy,
    TaskRecurrence,
    TaskSeries,
    complete_managed_task,
    run_task_worker,
    run_task_worker_until_idle,
    series_task_handler,
    task_occurrence,
    worker_until_idle_requested,
)
from cayu.tasks.cloud_worker_exits import cloud_worker_id

from configuration.finops import SCHEDULE, TIMEZONE, aws_is_configured
from integrations.aws import AwsSettings, read_account
from operations.daily import run_daily
from operations.reports import DAILY
from sample.account import sample_account


async def handle_daily(app: CayuApp, task: Task, worker_id: str) -> None:
    occurrence = task_occurrence(task)
    if occurrence and aws_is_configured() and not (task.input or {}).get("real"):
        # Queued while the account was made up, and due since. The first look at a real one comes at its
        # own hour or when someone asks for it, not because a worker happened to start.
        await complete_managed_task(app.task_store, task, worker_id, {"skipped": "It was queued before the account was connected."})
        return
    checked_on = (occurrence[1] if occurrence else datetime.now(UTC)).date()
    data = await read_account(AwsSettings.from_environment(), checked_on) if aws_is_configured() else sample_account()
    report = await run_daily(app, data)
    await complete_managed_task(app.task_store, task, worker_id, report)


async def ensure_schedule(app: CayuApp) -> None:
    """Save the daily series, or move it when its schedule was changed."""

    state = await app.task_store.load_task_series(DAILY)
    source = {"real": aws_is_configured()}
    # Connecting the account starts the schedule afresh, so days missed before it aren't caught up on.
    start_at = state.series.recurrence.start_at if state and state.series.task.input == source else datetime.now(UTC)
    series = TaskSeries(
        series_id=DAILY,
        recurrence=TaskRecurrence(cron=SCHEDULE, timezone=TIMEZONE, start_at=start_at),
        task=TaskCreate(type=DAILY, title="Daily cost check", restartable=True, input=source),
        # A day missed while nothing ran is checked once, late.
        misfire_policy=TaskMisfirePolicy.FIRE_ONCE,
    )
    if state is None or state.series != series:
        await app.task_store.save_task_series(series, requeue=True)


async def run_worker(app: CayuApp, stop: Any) -> Any:
    """`cayu worker finops`. On Cayu Cloud it returns when idle and is woken for the next check."""

    await ensure_schedule(app)
    handler = series_task_handler(app.task_store, handle_daily)
    options = {
        # On Cayu Cloud it names the worker's run, by which Cloud tells that a run was lost.
        "worker_id": await cloud_worker_id(f"finops-{uuid4().hex[:12]}"),
        # A check whose worker died is done again, or the schedule would wait for it for good. As soon
        # as its lease is over: one worker runs, and a second check asks nobody the same thing twice.
        "reconcile_abandoned_after_s": 0,
        "restart_abandoned": True,
    }
    if worker_until_idle_requested():
        return await run_task_worker_until_idle(app, app.task_store, handler, **options)
    return await run_task_worker(app, app.task_store, handler, stop=stop, **options)
