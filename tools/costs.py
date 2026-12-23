"""What the agent can look up: the latest report, and AWS itself through a script of its own."""

from __future__ import annotations

import json
from typing import Any

from cayu import CayuApp, Tool, ToolEffect, ToolResult, ToolSpec
from cayu.runtime import ExecutionProfileBehaviorIdentity

from integrations.aws import AwsReadFailed, AwsSettings, run_script
from operations.reports import latest

# A long result is stored whole, and the model pages through it with read_file (policies/context.py).


class ReadCostReport(Tool):
    spec = ToolSpec(
        name="read_cost_report",
        description="The latest daily report: each day's cost, what changed, and what could be saved.",
        effect=ToolEffect.NONE,
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        execution_profile_identity=ExecutionProfileBehaviorIdentity(
            name="finops.read_cost_report", behavior_version="1", implementation_version="1"
        ),
        max_terminal_payload_bytes=65536,
    )

    def __init__(self, app: CayuApp) -> None:
        self._app = app

    async def run(self, ctx: Any, args: dict[str, Any]) -> ToolResult:
        found = await latest(self._app)
        if found["report"] is None:
            return ToolResult(content="No check has finished yet. Someone can start one on the Costs page.")
        return ToolResult(content=json.dumps(found, default=str))


class RunAwsScript(Tool):
    spec = ToolSpec(
        name="run_aws_script",
        description=(
            "Run a short Python script that reads AWS with boto3, and get what it prints. It runs in a new sandbox "
            "with read-only access to Cost Explorer, CloudTrail events, CloudWatch metrics, Compute Optimizer, EC2 "
            "and RDS. boto3 finds its own credentials. Print only what you need. Each page of a Cost Explorer "
            "answer costs $0.01."
        ),
        effect=ToolEffect.NONE,
        input_schema={
            "type": "object",
            "properties": {"script": {"type": "string", "minLength": 1}},
            "required": ["script"],
            "additionalProperties": False,
        },
        execution_profile_identity=ExecutionProfileBehaviorIdentity(
            name="finops.run_aws_script", behavior_version="1", implementation_version="1"
        ),
        max_terminal_payload_bytes=65536,
    )

    async def run(self, ctx: Any, args: dict[str, Any]) -> ToolResult:
        try:
            worked, output = await run_script(AwsSettings.from_environment(), args["script"])
        except AwsReadFailed as error:
            return ToolResult(content=str(error), is_error=True)
        return ToolResult(content=output or "The script printed nothing.", is_error=not worked)
