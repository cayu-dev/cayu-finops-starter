"""Reads the latest daily report, for the Costs page and for the agent."""

from __future__ import annotations

from typing import Any

from cayu import CayuApp
from cayu.approvals import ToolCallProposalOutcome, ToolCallProposalStatus
from cayu.tasks import TaskOrder, TaskQuery, TaskStatus

DAILY = "finops-daily"
NOW = "finops-now-"
OPEN = (ToolCallProposalStatus.PENDING_APPROVAL, ToolCallProposalStatus.UNSETTLED)


async def latest(app: CayuApp) -> dict[str, Any]:
    # A check that came due while the schedule was paused completes with no report, so look past a few.
    newest = TaskQuery(type=DAILY, status=TaskStatus.COMPLETED, limit=5, order_by=TaskOrder.UPDATED_AT_DESC)
    done = [task for task in await app.task_store.list_tasks(newest) if "savings" in (task.result or {})]
    failed = await app.task_store.list_tasks(newest.model_copy(update={"status": TaskStatus.FAILED, "limit": 1}))
    report = dict(done[0].result) if done else None
    if report is not None:
        try:
            report["savings"] = [{**saving, "proposal": await _answer(app, saving["proposal"])} for saving in report["savings"]]
        except (KeyError, TypeError):
            # Written before its shape was changed. It counts as none, and the page asks for a new check.
            report = None
    problem = failed[0].error if failed and (not done or failed[0].updated_at > done[0].updated_at) else None
    return {
        "report": report,
        "checking": await unfinished(app) is not None,
        # A failed check never hides behind the last good one.
        "problem": None if problem is None else str(problem.get("message") or problem),
    }


async def _answer(app: CayuApp, proposal: dict[str, Any] | None) -> dict[str, Any] | None:
    """Where a saving stands now: it may have been answered since the report was written."""

    if proposal is None or proposal["status"] not in OPEN:
        return proposal
    now = await app.read_tool_call_proposal(proposal["session_id"])
    if now is None:
        return proposal
    return {**proposal, **standing(now)}


def standing(outcome: ToolCallProposalOutcome) -> dict[str, Any]:
    """How a question stands, for the page: with why it was declined or couldn't be sent, or where it went."""

    result = outcome.result
    failed = result.content if result is not None and outcome.status is ToolCallProposalStatus.FAILED else None
    sent = (result.structured if result is not None else None) or {}
    return {"status": outcome.status.value, "reason": failed or outcome.reason, "url": sent.get("url")}


async def unfinished(app: CayuApp) -> Any:
    """The check someone asked for, or the scheduled one while it runs."""

    # In the order a task goes through them, so one that moves on meanwhile isn't missed.
    for status in (TaskStatus.PENDING, TaskStatus.CLAIMED, TaskStatus.RUNNING):
        # A check whose worker died is not running any more, though it keeps its status for a while.
        for task in await app.task_store.list_tasks(TaskQuery(type=DAILY, status=status, fenced_after_worker_loss=False)):
            # The next scheduled check always waits in the queue; it isn't one asked for now.
            if status is not TaskStatus.PENDING or task.id.startswith(NOW):
                return task
    return None
