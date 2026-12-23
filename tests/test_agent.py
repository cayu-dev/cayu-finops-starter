from __future__ import annotations

import asyncio

from cayu.sessions import InMemorySessionStore
from cayu.tasks import InMemoryTaskStore
from cayu import Message, RunRequest, run_to_completion
from cayu.providers import ModelStreamEvent
from cayu.evals import ScriptedModelProvider

from app import build_app


def test_agent_runs_through_the_runtime() -> None:
    provider = ScriptedModelProvider(
        [
            ModelStreamEvent.text_delta("Agent result."),
            ModelStreamEvent.completed({"finish_reason": "stop"}),
        ]
    )

    async def run_once():
        # Closing the app releases what its sessions allocated, such as a
        # sandbox container, even when a test fails.
        async with build_app(
            provider=provider,
            session_store=InMemorySessionStore(),
            task_store=InMemoryTaskStore(),
        ) as app:
            return await run_to_completion(
                app,
                RunRequest(
                    agent_name="finops",
                    messages=[Message.text("user", "Handle this request")],
                ),
            )

    outcome = asyncio.run(run_once())

    assert outcome.ok
    assert outcome.final_text == "Agent result."
    assert len(provider.requests) == 1
