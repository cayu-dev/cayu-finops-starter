"""Where an approved saving goes: today, a GitHub issue. It is the agent's one effect, and never changes AWS.

To send approved savings somewhere else, change this file and the words on the page. The rest of the agent
uses only `declare_connection`, `destination`, `problem`, `arguments`, `TOOL` and `SHOWN`. Whatever sends it, asks `refusal` first."""

from __future__ import annotations

import hashlib
from typing import Any

from cayu import CayuApp, Tool, ToolEffect, ToolResult, ToolSpec
from cayu.connections import ConnectionCallError
from cayu.connectors.github import (
    GitHubClient,
    GitHubError,
    Marker,
    connections_from_environment,
    file_issue_once,
)
from cayu.runtime import ExecutionProfileBehaviorIdentity

from configuration.finops import github_repository
from domain.account import Resource
from domain.never_suggest import why_never
from domain.report import issue_body
from domain.savings import saving_from
from integrations.aws import AwsSettings, tags_now


def saving_key(saving_id: str) -> str:
    """A short, safe name for a saving, the same every day."""

    return hashlib.sha256(saving_id.encode()).hexdigest()[:24]


def declare_connection(app: CayuApp) -> None:
    """Name the connection, so that Cayu Cloud can offer to bind it with what it needs."""

    app.require_connection(
        "github",
        connectors=["github-app"],
        scopes=["issues:write", "metadata:read"],
        description="Open an issue for each saving a person approves.",
    )


def destination() -> str | None:
    """Where approved savings go. None: nobody is asked, and savings are only shown."""

    return github_repository()


def github_client() -> GitHubClient | None:
    """GitHub as this process reaches it: Cayu Cloud's connection, or `GITHUB_TOKEN`."""

    connections = connections_from_environment(permissions={"issues": "write"})
    return None if connections is None else GitHubClient(connections)


async def problem() -> str | None:
    """Why an approved issue couldn't be opened now, found by asking GitHub who we are."""

    try:
        github = github_client()
        if github is None:
            return "GitHub isn't connected yet, so nothing here can be approved. The README says how to connect it."
        await github.login()
    except (GitHubError, ConnectionCallError) as error:
        return f"GitHub isn't connected: {error}"
    return None


async def refusal(saving: dict[str, Any]) -> str | None:
    """Why an approved saving may not be sent after all. A rule or a tag may be newer than the question."""

    known = tuple(Resource(**resource, tags=None) for resource in saving["resources"])
    why = why_never(saving_from(saving, await tags_now(AwsSettings.from_environment(), known)))
    return f"Not sent. {why}" if why else None


class OpenSavingsIssue(Tool):
    spec = ToolSpec(
        name="open_savings_issue",
        description="Open a GitHub issue for one saving.",
        # The issue carries a hidden marker, so a repeat finds it instead of opening another.
        effect=ToolEffect.IDEMPOTENT,
        input_schema={
            "type": "object",
            "properties": {
                "repository": {"type": "string", "minLength": 1},
                "saving": {"type": "object"},
                "title": {"type": "string", "minLength": 1},
                "body": {"type": "string", "minLength": 1},
            },
            "required": ["repository", "saving", "title", "body"],
            "additionalProperties": False,
        },
        execution_profile_identity=ExecutionProfileBehaviorIdentity(
            name="finops.open_savings_issue", behavior_version="2", implementation_version="1"
        ),
        # One line with a link; Cayu reserves at least this much for any tool.
        max_terminal_payload_bytes=65536,
    )

    async def run(self, ctx: Any, args: dict[str, Any]) -> ToolResult:
        if why := await refusal(args["saving"]):
            return ToolResult(content=why, is_error=True)
        github = github_client()
        if github is None:
            return ToolResult(content="GitHub isn't connected. Set GITHUB_TOKEN.", is_error=True)
        written = await file_issue_once(
            github, args["repository"], args["title"], args["body"],
            Marker(f"finops:{saving_key(args['saving']['id'])}"), login=await github.login(),
        )  # fmt: skip
        return ToolResult(content=f"Opened {written.url}", structured={"url": written.url, "number": written.number})


TOOL = OpenSavingsIssue
# What the person sees before deciding: everything that leaves, not only the tool's name. The argument that
# isn't here, `saving`, stays inside: it is what `refusal` and the marker go by.
SHOWN = ("repository", "title", "body")


def arguments(where: str, saving: dict[str, Any], account: str) -> dict[str, Any]:
    return {
        "repository": where,
        "saving": saving,
        "title": f"{saving['title']} ({saving['estimate']})",
        "body": issue_body(saving, account),
    }
