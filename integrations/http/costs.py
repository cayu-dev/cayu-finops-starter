"""THE AGENT'S OWN. The Costs page's routes: the latest daily report, and checking now."""

from __future__ import annotations

from typing import Any

from cayu import CayuApp
from cayu.server.app_errors import AppErrorRoute
from cayu.server.etag import tagged_json
from cayu.server.operator_sign_in import may_change_dependency
from cayu.tasks import TaskCreate, TaskOrder, TaskQuery
from fastapi import APIRouter, Depends, Request, Response

from operations.reports import DAILY, NOW, latest, unfinished


def build_costs_router(app: CayuApp, *, person: Any) -> APIRouter:
    router = APIRouter(route_class=AppErrorRoute)

    @router.get("/costs")
    async def costs(request: Request, response: Response, signed_in: Any = Depends(person)) -> Any:
        return tagged_json(request, response, await latest(app))

    @router.post("/costs/check", dependencies=[Depends(may_change_dependency(person))])
    async def check_now() -> dict[str, str]:
        """Queue a check for the worker, unless one is already waiting or running."""

        # Checks are numbered, and an id is taken once. The number is read first: a check someone else
        # asks for after this line takes the same id, and one asked for before it is found below.
        asked = await app.task_store.list_tasks(TaskQuery(type=DAILY, q=NOW, limit=1, order_by=TaskOrder.CREATED_AT_DESC))
        waiting = await unfinished(app)
        if waiting is not None:
            return {"task_id": waiting.id}
        task_id = f"{NOW}{int(asked[0].id.removeprefix(NOW)) + 1 if asked else 1}"
        try:
            await app.create_task(TaskCreate(task_id=task_id, type=DAILY, title="Cost check, asked for", restartable=True))
        except ValueError:
            if await app.task_store.load_task(task_id) is None:
                raise
        return {"task_id": task_id}

    return router
