"""Context selection, compaction, and large tool-result policy seam."""

import warnings

from cayu import AgentSpec, CayuApp
from cayu.context import AdaptiveCompactionContextPolicy, ContextPolicy, ModelCompactor
from cayu.evals import ScriptedModelProvider
from cayu.tools import ArtifactExternalizingToolResultPolicy, ToolResultProjectionPolicy


def build_compaction_policy(app: CayuApp, agent: AgentSpec) -> ContextPolicy | None:
    """Compact a long session before its next request outgrows the model's window.

    On every request the policy looks up the model's context window and output
    limit in Cayu's model catalog, and compacts when the next request would leave
    too little room for the reply and the summary. The agent's own model writes
    the summary, which is kept in the session checkpoint; the transcript itself is
    not changed. max_context_tokens= or max_context_ratio= make it compact earlier.

    A model the catalog doesn't list, or one whose window can't hold the reply,
    the summary and recent context, can't be budgeted, so this returns None (with
    a warning for a live provider) and the agent sends its whole history. To
    compact for an unlisted model, pass model_catalog= with a ModelInfo for it; for
    a large output limit, cap the reply in the agent's provider options. Return
    None to turn compaction off.

    A provider that serves its models' limits (the Cayu Gateway does) is sized from
    them instead, read on the agent's first request rather than here. If they
    can't size the model then, the agent runs without compaction and the worker
    logs one warning saying why (uncompacted_if_unsized=True), rather than failing
    its requests.
    """

    provider = app.get_provider(agent.provider_name)
    if provider.serves_model_limits:
        return AdaptiveCompactionContextPolicy(
            compactor=ModelCompactor(provider=provider, model=agent.model),
            uncompacted_if_unsized=True,
        )
    try:
        # Keep ModelCompactor's default prompt: a custom prompt makes the compaction's
        # identity local to this process, so a paused session can't resume after a
        # restart.
        # Asking a person about a saving is a session of this agent too, but runs no model, so it has
        # no window to size. Without uncompacted_if_unsized, Cayu refuses it and nobody is asked.
        policy = AdaptiveCompactionContextPolicy(
            compactor=ModelCompactor(provider=provider, model=agent.model),
            uncompacted_if_unsized=True,
        )
        # Budget the agent's requests now, the way the runtime will, so a model the
        # policy can't size is found here and not on every request.
        policy.resolve_agent_budget(agent, provider)
    except ValueError as error:
        # A scripted provider (in tests, or before a provider is set up) runs no
        # real model, so only a live one is worth a warning.
        if not isinstance(provider, ScriptedModelProvider):
            warnings.warn(
                f"This agent does not compact its history (see policies/context.py): "
                f"{error}",
                stacklevel=2,
            )
        return None
    return policy


def build_tool_result_projection_policy() -> ToolResultProjectionPolicy | None:
    """Store an oversized tool result as an artifact and show the model a preview.

    The model reads the rest with read_file(artifact_id=...), page by page. The
    artifact goes to the artifact store of the environment the tool runs in. An
    agent without one (such as a slice registered with no environment) keeps its
    results inline, as if this policy were off. Return None to keep every tool
    result inline.
    """

    return ArtifactExternalizingToolResultPolicy(
        keep_inline_without_artifact_store=True,
    )
