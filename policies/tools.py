"""Which tools the agent sees, and which wait for a person."""

from cayu.runtime import ExecutionProfileBehaviorIdentity
from cayu.tools import (
    EveryCallRule,
    ParameterConstrainedToolPolicy,
    RequiredFieldRule,
    StaticToolExposurePolicy,
    ToolExposurePolicy,
    ToolPolicy,
    ToolPolicyDecision,
)

_TOOL_POLICY_IDENTITY = ExecutionProfileBehaviorIdentity(
    name="cayu-finops-starter.standard.tool_policy",
    behavior_version="3",
    implementation_version="3",
)


def build_tool_policy(external_tool_names: tuple[str, ...]) -> ToolPolicy:
    """Every call of a tool that writes somewhere waits for a person."""

    # A question with no text is refused; any other pauses the session until someone answers.
    rules = {"ask_user": (RequiredFieldRule("question"),)}
    for name in external_tool_names:
        rules[name] = (EveryCallRule(),)
    return ParameterConstrainedToolPolicy(
        rules,
        decision=ToolPolicyDecision.REQUIRE_APPROVAL,
        execution_profile_identity=_TOOL_POLICY_IDENTITY,
    )


def build_tool_exposure_policy(tools: tuple[str, ...]) -> ToolExposurePolicy:
    """The model sees exactly these tools. Registering one isn't enough."""

    return StaticToolExposurePolicy(profile_id="standard-local-v1", tools=tools)
