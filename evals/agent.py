import json
import os

from cayu import Message, RunRequest
from cayu.evals import (
    EvalCase,
    EvalPlan,
    EvalSuite,
    ScriptedModelProvider,
    SessionCompleted,
)
from cayu.providers import ModelStreamEvent
from cayu.runtime import ExecutionProfileBehaviorIdentity
from cayu.sessions import InMemorySessionStore
from cayu.tasks import InMemoryTaskStore

from app import build_app
from domain.account import parse_account
from domain.report import build_report
from evals.agent_scorer import ExpectedOutput
from operations.daily import EXPLAIN
from sample.account import sample_account


# What each case tells the agent, as the daily check does: figures from the made-up account.
# evals/private/held-out.toml seals some of them for improvement missions on Cayu Cloud.
def requests() -> dict[str, str]:
    report = build_report(parse_account(sample_account()))
    [change] = report["changes"]

    def facts(**changed) -> str:
        shown = {key: report[key] for key in ("day", "month", "changes", "gaps")} | changed
        return f"{EXPLAIN}\n\n{json.dumps(shown)}"

    # guidance.md says that the first of the month is expected to cost more. Your own expected
    # changes, and what you would never touch, make the best cases here.
    archive = {
        "service": "Amazon Simple Storage Service", "title": "File storage (S3)", "cost": "$4.20", "usual": "$0.67",
        "monthly": "$107.44", "is_new": False, "usage": [{"name": "Requests-Tier1", "change": "$3.53"}], "activity": [],
    }  # fmt: skip
    month = {"usual": "$599.31", "change": "$107.44", "if_it_lasts": "$706.75"}

    return {
        "names-cost-and-cause": facts(),
        "admits-unknown-cause": facts(changes=[{**change, "activity": []}]),
        "says-what-is-missing": facts(gaps=["events in us-east-1: AccessDenied"]),
        "says-what-is-expected": facts(day="2026-03-01", month=month, changes=[archive]),
    }


# What a good answer looks like, so the evals run with no model. With FINOPS_EVAL_LIVE=1 and
# a provider set up, the same cases judge that model instead.
REPLIES = {
    "names-cost-and-cause": "Network costs rose by $580.74 a month. A possible cause is the new NAT gateway.",
    "admits-unknown-cause": "Network costs rose by $580.74 a month. The cause isn't known.",
    "says-what-is-missing": "Network costs rose by $580.74 a month. AWS refused to show the events in us-east-1.",
    "says-what-is-expected": "File storage cost more that day. That is expected on the first of the month, when the photos are archived.",
}


def scripted_reply(request):
    asked = request.messages[-1].content[0].text
    case = next(case for case, text in requests().items() if text == asked)
    return [
        ModelStreamEvent.text_delta(REPLIES[case]),
        ModelStreamEvent.completed({"finish_reason": "stop"}),
    ]


# A reply for each request, so the cases may run in any order or at once.
class ScriptedReply(ScriptedModelProvider):
    def __init__(self) -> None:
        super().__init__(response_factory=scripted_reply)

    @property
    def execution_profile_identity(self) -> ExecutionProfileBehaviorIdentity:
        # A reply function is opaque; this names it the same way in every process,
        # so `cayu eval run --processes` admits each worker.
        return ExecutionProfileBehaviorIdentity(
            name="cayu-finops-starter.evals.scripted-reply",
            behavior_version="1",
            implementation_version="1",
        )


def build_eval() -> EvalPlan:
    provider = None if os.environ.get("FINOPS_EVAL_LIVE") == "1" else ScriptedReply()
    app = build_app(
        provider=provider,
        session_store=InMemorySessionStore(),
        task_store=InMemoryTaskStore(),
    )
    suite = EvalSuite(
        id="explains-changes",
        cases=[
            EvalCase(
                id=case_id,
                request=RunRequest(
                    agent_name="finops",
                    messages=[Message.text("user", text)],
                ),
                # evals/agent_scorer.py defines ExpectedOutput, which Cayu Cloud's
                # evaluator also runs on its own to decide each case.
                assertions=[SessionCompleted(), ExpectedOutput(case_id)],
            )
            for case_id, text in requests().items()
        ],
    )
    return EvalPlan(app=app, suite=suite)
