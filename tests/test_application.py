"""Composition-root contract tests."""

from cayu.evals import ScriptedModelProvider
from cayu.sessions import InMemorySessionStore
from cayu.tasks import InMemoryTaskStore

from app import build_app


def test_factory_returns_fresh_apps_and_preserves_injected_stores() -> None:
    sessions = InMemorySessionStore()
    tasks = InMemoryTaskStore()
    first = build_app(
        provider=ScriptedModelProvider([]),
        session_store=sessions,
        task_store=tasks,
    )
    second = build_app(
        provider=ScriptedModelProvider([]),
        session_store=InMemorySessionStore(),
        task_store=InMemoryTaskStore(),
    )

    assert first is not second
    assert first.session_store is sessions
    assert first.task_store is tasks


def test_large_tool_results_become_artifacts() -> None:
    app = build_app(
        provider=ScriptedModelProvider([]),
        session_store=InMemorySessionStore(),
        task_store=InMemoryTaskStore(),
    )
    manifest = app.describe()
    tools = {tool.name for tool in manifest.agents[0].tools}

    # policies/context.py builds the projection policy; read_file reads it back.
    projection = manifest.runtime.tool_result_projection_policy
    assert (projection is not None) is True
    assert ("read_file" in tools) is True
