# Open a pull request instead of an issue

Use this when servers and databases are described in a repository (Terraform, CloudFormation), so an approved saving
can arrive as the change itself. The example covers one kind: moving a server to a smaller size. A
saving that has no known place in the code still becomes an issue.

## Ask first

- Which repository and branch, and which file describes which resource? Look in the repository first.
- What runs when a pull request is opened or merged? If merging applies the change, say so in the body.
- Who reviews it? The approval in the Inbox is for opening the pull request. Merging stays with them.

## Steps

1. New file `domain/in_code.py`. It names one block and one attribute in the file. If that block doesn't say
   the old size any more, nothing is changed. This one reads Terraform as `terraform fmt` writes it. For CloudFormation, find the resource by its
   logical id.

   ```python
   """Where a resource is described, for savings that can be made as a change to a file."""

   from __future__ import annotations

   import re

   # The branch pull requests go to.
   BASE = "main"
   # A resource's ARN, and what sets its size: the file, the block's first line and the attribute. PUT YOUR OWN HERE.
   FILES = {
       "arn:aws:ec2:us-east-1:velomarrow:instance/i-sample-web": ("infra/web.tf", 'resource "aws_instance" "web" {', "instance_type"),
   }


   def resized(text: str, block: str, attribute: str, old: str, new: str) -> str:
       """The file with this one attribute of this one block changed. Another block's size is never touched."""

       lines = text.splitlines(keepends=True)
       starts = [number for number, line in enumerate(lines) if line.rstrip() == block]
       if len(starts) != 1:
           raise ValueError(f"Nothing was changed: the file has {len(starts)} blocks that begin with {block}")
       end = next((n for n in range(starts[0], len(lines)) if lines[n].rstrip() == "}"), len(lines))
       sets = [n for n in range(starts[0], end) if re.match(rf"\s*{re.escape(attribute)}\s*=", lines[n])]
       if len(sets) != 1 or not re.search(rf'=\s*"{re.escape(old)}"\s*$', lines[sets[0]]):
           raise ValueError(f'Nothing was changed: {attribute} is no longer "{old}" in {block}')
       lines[sets[0]] = lines[sets[0]].replace(f'"{old}"', f'"{new}"')
       return "".join(lines)
   ```

2. In `domain/savings.py`, add `resize: tuple[str, str] | None = None` as the last field of `Saving`, and set
   `resize=(found.current, best.name)` in `_oversized`. In `_saving` (`domain/report.py`), add
   `"resize": list(saving.resize) if saving.resize else None`. A report is stored as JSON, which has no tuples. In `saving_from`, turn it
   back: `resize=tuple(data["resize"]) if data["resize"] else None`.

3. New file `tools/savings_pull_request.py`. The person approves the arguments, so they hold the whole change.

   ```python
   """A pull request for a saving a person approved. It is never merged here."""

   from __future__ import annotations

   from typing import Any

   from cayu import Tool, ToolEffect, ToolResult, ToolSpec
   from cayu.connectors.github import GitHubClient, connections_from_environment, open_pull_request_once
   from cayu.runtime import ExecutionProfileBehaviorIdentity

   from domain.in_code import resized
   from tools.approved_saving import refusal, saving_key


   def github_client() -> GitHubClient | None:
       connections = connections_from_environment(permissions={"contents": "write", "pull_requests": "write"})
       return None if connections is None else GitHubClient(connections)


   class OpenSavingsPullRequest(Tool):
       spec = ToolSpec(
           name="open_savings_pull_request",
           description="Open a pull request for one saving.",
           # The branch is named after the saving, so a repeat finds its pull request.
           effect=ToolEffect.IDEMPOTENT,
           input_schema={
               "type": "object",
               "properties": {
                   "repository": {"type": "string", "minLength": 1},
                   "base": {"type": "string", "minLength": 1},
                   "path": {"type": "string", "minLength": 1},
                   "block": {"type": "string", "minLength": 1},
                   "attribute": {"type": "string", "minLength": 1},
                   "old": {"type": "string", "minLength": 1},
                   "new": {"type": "string", "minLength": 1},
                   "saving": {"type": "object"},
                   "title": {"type": "string", "minLength": 1},
                   "body": {"type": "string", "minLength": 1},
               },
               "required": ["repository", "base", "path", "block", "attribute", "old", "new", "saving", "title", "body"],
               "additionalProperties": False,
           },
           execution_profile_identity=ExecutionProfileBehaviorIdentity(
               name="finops.open_savings_pull_request", behavior_version="1", implementation_version="1"
           ),
           max_terminal_payload_bytes=65536,
       )

       async def run(self, ctx: Any, args: dict[str, Any]) -> ToolResult:
           # It may have become one that must be left alone since it was asked about.
           if why := await refusal(args["saving"]):
               return ToolResult(content=why, is_error=True)
           github = github_client()
           if github is None:
               return ToolResult(content="GitHub isn't connected.", is_error=True)
           path = f"/repos/{args['repository']}/contents/{args['path']}"
           try:
               now = await github.text(path, query={"ref": args["base"]})
               text = resized(now, args["block"], args["attribute"], args["old"], args["new"])
           except ValueError as error:
               return ToolResult(content=str(error), is_error=True)
           opened = await open_pull_request_once(
               github, args["repository"], branch=f"finops/{saving_key(args['saving']['id'])}", base=args["base"],
               title=args["title"], body=args["body"], files={args["path"]: text}, keep_modes=True,
           )  # fmt: skip
           return ToolResult(content=f"Opened {opened.url}", structured={"url": opened.url, "number": opened.number})
   ```

4. Register it, in three places:
   - `proposal_tools=[TOOL(), OpenSavingsPullRequest()]` in `agents/registration.py`. Tools there are
     never offered to the model.
   - its name in `external_effect_tool_names` (`tools/registration.py`), so that every call waits for a person.
   - `"open_savings_pull_request": ("repository", "base", "path", "block", "attribute", "old", "new", "title", "body")` in `shown`
     (`policies/review.py`), so that the person sees the change.

   Then add `"contents:write"` and `"pull_requests:write"` to the scopes in `declare_connection` (`tools/approved_saving.py`), and to its test.

5. In `_propose` (`operations/daily.py`), choose the tool. Keep the session's name as it is: one question for each saving.

   ```python
           tool = approved_saving.TOOL.spec.name
           if saving["resize"] and (where_it_is := FILES.get(saving["resources"][0]["arn"])):
               tool = OpenSavingsPullRequest.spec.name
               path, block, attribute = where_it_is
               old, new = saving["resize"]
               arguments |= {"base": BASE, "path": path, "block": block, "attribute": attribute, "old": old, "new": new}
           outcome = await app.propose_tool_call(AGENT.name, tool, arguments, session_id=session_id, title=arguments["title"])
   ```

6. In `web/src/agent/costs.tsx`, "Open the issue" and the words around it now also mean a pull request. Build the page.
7. The rule sentence in `prompts/agent.py` says that an approval opens an issue. Add the pull request.

`test_the_review_leaves_nothing_out` (`tests/test_approvals.py`) compares the arguments of every tool that is proposed with what the person sees, so also of this one. An approval that fails, for
example because the file changed, says why on the page and is asked again by the next check.

## Test without an account

The tests that are there approve the first saving and expect an issue. Keep them on issues: in the `github` fixture in
`tests/conftest.py`, add `monkeypatch.setattr("operations.daily.FILES", {})`.

`cayu.connectors.github.testing.FakeGitHub` keeps files, branches and pull requests. In `tests/test_pull_request.py`:

```python
import asyncio

import pytest
from cayu.approvals import ToolApprovalDecision

from domain.in_code import FILES, resized
from operations.daily import run_daily
from operations.reports import standing
from sample.account import sample_account
from tests.conftest import REPOSITORY, an_app, decide
from tools import savings_pull_request

[(ARN, (FILE, BLOCK, ATTRIBUTE))] = FILES.items()


def _file(web, worker="m5.2xlarge"):
    return f"""{BLOCK}
  instance_type = "{web}"
}}

resource "aws_instance" "worker" {{
  instance_type = "{worker}"
}}
"""


def _approve(github, monkeypatch, text):
    github.add_branch(REPOSITORY, "main", ["a" * 40])
    github.set_file(REPOSITORY, FILE, text.encode(), ref="main")
    monkeypatch.setattr("operations.daily.FILES", FILES)
    monkeypatch.setattr(savings_pull_request, "github_client", github.client)
    app, _ = an_app()

    async def exercise():
        async with app:
            asked = (await run_daily(app, sample_account() | {"real": True}))["savings"][0]
            assert not github.repository(REPOSITORY).pulls
            await decide(app, asked, ToolApprovalDecision.APPROVE)
            return await app.read_tool_call_proposal(asked["proposal"]["session_id"])

    return asyncio.run(exercise())


def test_an_approved_resize_becomes_a_pull_request(github, monkeypatch):
    done = _approve(github, monkeypatch, _file("m5.2xlarge"))
    assert done.result.structured["url"]
    [pull] = github.repository(REPOSITORY).pulls
    assert pull.base == "main" and "m5.xlarge" in pull.title


def test_only_the_approved_server_changes():
    assert resized(_file("m5.2xlarge"), BLOCK, ATTRIBUTE, "m5.2xlarge", "m5.xlarge") == _file("m5.xlarge")


@pytest.mark.parametrize("text", [_file("m5.large"), _file("m5.2xlarge") * 2, _file("m5.2xlarge").replace('"web"', '"shop"')])
def test_when_it_no_longer_matches_nothing_is_written_and_the_page_says_so(github, monkeypatch, text):
    """The worker still has the old size, and stays as it is."""

    done = _approve(github, monkeypatch, text)
    assert not github.repository(REPOSITORY).pulls
    assert standing(done)["status"] == "failed" and "Nothing was changed" in standing(done)["reason"]
```

## Check with the real one

Ask before the first one. The token or GitHub App needs `contents` and `pull_requests` write on that one repository, and
`issues` write for the rest. On Cayu Cloud, bind the connection again with all of it, because a new binding replaces the old one:

```bash
uv run cayu cloud connections bind github team-github --application YOUR_APPLICATION --repository example/infra \
  --scope issues:write --scope contents:write --scope pull_requests:write --scope metadata:read
```

Try a test repository. Read the diff, then see what runs on the pull request before anyone
merges it.
