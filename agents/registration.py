"""Builds the agent: its prompt, its tools and the policies they run under."""

from cayu import AgentSpec, CayuApp
from cayu.providers import ModelProvider
from cayu.context import (
    AdaptiveCompactionContextPolicy,
    ContextPolicy,
    ModelCompactor,
)
from cayu.evals import ScriptedModelProvider
from cayu.connections import ModelSlot
from cayu.tools import current_time_tool
import warnings

from agents.agent import AGENT
from configuration import resolve_configured_agent
from policies.context import build_compaction_policy
from policies.tools import build_tool_exposure_policy, build_tool_policy
from prompts.agent import system_prompt
from tools.registration import build_agent_tools, external_effect_tool_names
from tools.costs import ReadCostReport, RunAwsScript
from tools.approved_saving import TOOL, declare_connection
from configuration.finops import scripts_are_allowed


def _agent(provider: ModelProvider | None) -> AgentSpec:
    agent = resolve_configured_agent(AGENT).model_copy(update={"system_prompt": system_prompt()})
    return agent if provider is None else agent.model_copy(update={"provider_name": provider.name})


def _primary_model_slot(app: CayuApp, model: str) -> str | None:
    """Declare the "primary" model slot, with the agent's own model as its default.

    In Cayu Cloud the Organization binds the slot to one of its approved models, and new
    sessions use it. A model id a slot can't hold (such as one with "@") runs without it.
    """

    if not ModelSlot.is_model_id(model):
        warnings.warn(
            f"The model {model!r} can't be a model slot's default, so the agent runs "
            "without the 'primary' slot and Cayu Cloud can't bind its model.",
            stacklevel=2,
        )
        return None
    app.require_model("primary", default=model, label="Primary model")
    return "primary"


def build_context_overflow_policy(
    app: CayuApp, agent: AgentSpec
) -> ContextPolicy | None:
    """How a step's request is rebuilt when the model says it is too long.

    Without this policy a context-window overflow fails the session. With it,
    Cayu rebuilds that request once: the agent's own model summarizes the older
    messages, and the newest messages that fit follow the summary. The summary is
    kept in the session checkpoint; the transcript itself is not changed. The
    summary is one extra model call, made only on overflow.

    How much recent context is kept comes from the model's context window and
    output limit in Cayu's model catalog, budgeted the way policies/context.py
    budgets compaction: the window less room for the reply and the summary, and
    at most half of that kept verbatim. A model the catalog doesn't list, or one
    whose window can't hold the reply, the summary and recent context, can't be
    budgeted, so this returns None (with a warning for a live provider) and an
    overflow fails the session. To recover for an unlisted model, pass
    model_catalog= with a ModelInfo for it to AdaptiveCompactionContextPolicy
    below; for a large output limit, cap the reply in the agent's provider
    options. Return None to turn recovery off.
    """

    provider = app.get_provider(agent.provider_name)
    try:
        budgeting = AdaptiveCompactionContextPolicy(
            compactor=ModelCompactor(provider=provider, model=agent.model)
        )
        budget = budgeting.resolve_agent_budget(agent, provider)
    except ValueError as error:
        # A scripted provider (in tests, or before a provider is set up) runs no
        # real model, so only a live one is worth a warning.
        if not isinstance(provider, ScriptedModelProvider):
            warnings.warn(
                "This agent does not recover from a context overflow "
                f"(see build_context_overflow_policy): {error}",
                stacklevel=2,
            )
        return None
    return budgeting.checkpoint_policy(budget)


def register_agents(app: CayuApp, *, provider_override: ModelProvider | None = None) -> None:
    agent = _agent(provider_override)
    tools = [*build_agent_tools(), current_time_tool(app), ReadCostReport(app)]
    if scripts_are_allowed():
        tools.append(RunAwsScript())
    declare_connection(app)
    app.register_agent(
        agent,
        model_slot=_primary_model_slot(app, agent.model),
        tools=tools,
        # Only the daily check raises this, never the model, and a person approves each one.
        proposal_tools=[TOOL()],
        # Long conversations are summarized before, or once, they outgrow the model's window.
        context_policy=build_compaction_policy(app, agent),
        context_overflow_policy=build_context_overflow_policy(app, agent),
        tool_exposure_policy=build_tool_exposure_policy(tuple(tool.spec.name for tool in tools)),
        tool_policy=build_tool_policy(external_effect_tool_names()),
    )
