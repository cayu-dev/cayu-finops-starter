"""The tools the agent has besides its own (`tools/costs.py`)."""

from cayu import Tool
from cayu.tools import ListArtifactsTool, ReadFileTool, UserInputTool

from tools.approved_saving import TOOL


def build_agent_tools() -> tuple[Tool, ...]:
    # The first two page through a long result that policies/context.py stored as an artifact.
    return (ListArtifactsTool(), ReadFileTool(), UserInputTool())


def external_effect_tool_names() -> tuple[str, ...]:
    """The tools whose every call waits for a person (`policies/tools.py`). A new tool that writes
    somewhere belongs in this list."""

    return (TOOL.spec.name,)
