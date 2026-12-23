"""The agent's name and model. `agents/registration.py` adds what it is told (`prompts/agent.py`)."""

from cayu import AgentSpec

from configuration import configured_model, configured_provider_name

AGENT = AgentSpec(
    name="finops",
    model=configured_model(),
    provider_name=configured_provider_name(),
)
