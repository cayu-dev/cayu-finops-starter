"""THE AGENT'S OWN. The Agent's HTTP API, which `cayu serve` serves under /app
([tool.cayu.serve] routers in pyproject.toml), next to Cayu's API at /api and its Developer
dashboard at /cayu/. The web app at / (web/, [tool.cayu.serve] ui) calls only these routes.

- /app/costs: the latest report, for the Costs page (`costs.py`).
- /app/whoami, /app/task-runs and /app/inbox: the routes every Agent's web app reads
  (integrations/http/generated/), given who this Agent's people are (`person` below). Its
  /app/settings and /app/overview have no page here.
- /app/task-series: the task series the Agent's task store keeps, which its operators
  read and a role that may change things pauses and resumes
  (integrations/http/generated/task_series.py).
- The Agent's own routes go on `router` below, behind the same sign-in.

Its people are its operators, who sign in as they do to the Developer dashboard: under
`cayu serve --dev` the person running it, on a loopback address only; deployed, through the
auth target `[tool.cayu.serve].auth` names, so Cayu Cloud's operators come with their Cloud
roles (`cayu.server.operator_sign_in`).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from cayu import CayuApp
from cayu.server.app_errors import AppErrorRoute
from cayu.server.operator_sign_in import operator_person_dependency, operator_roles
from configuration.settings import configured_cloud_application
from integrations.http.costs import build_costs_router
from integrations.http.generated import Metric, OverviewContext, Person, build_generated_router
from integrations.http.generated.task_runs import operator_tasks
from integrations.http.generated.task_series import router as task_series_router

# The agent the web app starts conversations with.
AGENT_NAME = "finops"
# The Agent's application in Cayu Cloud when Cloud doesn't say (CAYU_CLOUD_APPLICATION_ID):
# the slug `cayu cloud init` makes from the project's name.
CLOUD_APPLICATION = "cayu-finops-starter"


def build_router(app: CayuApp, *, development: bool, auth: Any = None) -> APIRouter:
    """The routes under /app. `auth` is the auth dependency `cayu serve` resolved (`--auth`
    over `[tool.cayu.serve].auth`), or None under `cayu serve --dev`."""

    # Cayu Cloud's roles, as far as `auth` lets them use the Developer dashboard: every
    # operator reads and decides what waits for a person, admins and developers change
    # things, and under OPERATOR_ONLY_AUTH a `member` is the application's own user, not an
    # operator. With a protected review policy, approvals are decided where the review is
    # shown, on the Developer dashboard, so nobody decides here.
    rule = operator_roles(
        auth, person=Person, decide=() if app.human_review_purpose is not None else None
    )
    person = operator_person_dependency(auth, development=development, rule=rule)
    # Raising cayu.server.app_errors.NotFound, Forbidden, Conflict or Invalid answers 404,
    # 403, 409 or 422 with its message; see `cayu guide app-ui`.
    router = APIRouter(prefix="/app", route_class=AppErrorRoute)
    router.include_router(
        build_generated_router(
            app,
            person=person,
            application=cloud_application(),
            overview_metrics=_no_metrics,
            # Operators see every task, as on the Developer dashboard.
            read_tasks=operator_tasks,
        )
    )
    # Operators see every task series too, and pause and resume them where their role may
    # change things.
    router.include_router(task_series_router(app, person=person))

    router.include_router(build_costs_router(app, person=person))

    @router.get("/agent")
    async def agent(signed_in: Person = Depends(person)) -> dict[str, str]:
        """The agent the web app's Conversations are with."""

        return {"name": AGENT_NAME}

    # The Agent's own routes, behind the same sign-in:
    #
    #     @router.get("/findings")
    #     async def findings(signed_in: Person = Depends(person)) -> list[dict]: ...
    #
    # A route that changes the Agent's state takes
    # `Depends(may_change_dependency(person))` (cayu.server.operator_sign_in) instead, which
    # refuses a role that may not change things.
    return router


async def _no_metrics(context: OverviewContext) -> list[Metric]:
    """The generated /app/overview asks for some; no page shows them."""

    return []


def cloud_application() -> str:
    """The application the `cayu cloud settings` commands in /app/settings name: the one Cayu Cloud runs this Agent as, else the one `cayu cloud init` would create."""

    return configured_cloud_application() or CLOUD_APPLICATION
