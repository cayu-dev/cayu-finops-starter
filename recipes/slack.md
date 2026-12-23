# Post the report to Slack

Use this when people read Slack and won't open a page. Cayu has the Slack client, so don't write one.

## Ask first

- Which channel? Everyone in it will see resource names and amounts. Start with a small one.
- Every day, or only when something changed? This recipe posts when something changed, when something
  couldn't be read or compared, and when a check failed.
- Which team should be mentioned for what? A mention notifies people, so it comes from a fixed list and never from a name in AWS.
- Do approved savings go here too, instead of GitHub? See the end of the steps.
- At what address do people open the page? The message links to it.
- Who can add an app to the workspace? It needs a bot token with `chat:write` and `channels:history`
  (`groups:history` for a private channel), and has to be invited to the channel.

## Steps

1. In `configuration/finops.py`, add the page's address and the channel. Naming a channel is the owner's
   approval to post there, so say that in the README.

   ```python
   # Where people open the Costs page, for links to it. Empty: no link.
   PAGE_URL = ""
   # Whom to mention when a service's cost changes, by its name on the bill: a user group's id from Slack.
   # A service that isn't here says "Nobody is named for this", so that it doesn't get lost.
   TEAMS = {"Amazon Relational Database Service": "S0123456789"}


   def slack_channel() -> str | None:
       """The id of the channel the report goes to, such as C0123456789. Unset: it is not posted."""

       return _text("FINOPS_SLACK_CHANNEL")
   ```

   Add `FINOPS_SLACK_CHANNEL` and `SLACK_BOT_TOKEN` to `.env.example`, and `"SLACK_BOT_TOKEN"` to the names
   `tests/conftest.py` removes.

2. New file `domain/slack.py`, the text. Slack reads `&`, `<` and `>` as markup, so a resource's name could
   otherwise mention the whole channel.

   ```python
   """The report as one Slack message."""

   from __future__ import annotations

   from typing import Any


   def slack_text(report: dict[str, Any], page: str, limit: int, teams: dict[str, str]) -> str:
       # The model's words may cover all changes at once, so who is asked stands beside the figures.
       lines = [_change(change, teams) for change in report["changes"]] or [_quiet(report)]
       if words := (report["explanation"] or {}).get("text"):
           lines += ["", *safe(words).splitlines()]
       waiting = sum((s["proposal"] or {}).get("status") == "pending_approval" for s in report["savings"])
       end = []
       if report["gaps"]:
           end.append(safe(f"Couldn't be read, so it is missing here: {'; '.join(report['gaps'])[:500]}"))
       if waiting:
           end.append(f"Suggestions waiting for an answer: {waiting}")
       if page:
           end.append(f"<{page}|Open the report>")
       text, rest = "\n".join(lines), "\n".join(["", *end])
       more = "\nThe rest is in the report."
       if len(text) + len(rest) > limit:
           # Cut between lines, so that no figure or link is cut in half.
           while lines and len("\n".join(lines)) + len(more) + len(rest) > limit:
               lines.pop()
           text = "\n".join(lines) + more
       return text + rest


   def _quiet(report: dict[str, Any]) -> str:
       return "Nothing unusual in what could be read." if report["compared"] else "There was nothing to compare, so what is unusual isn't known."


   def _change(change: dict[str, Any], teams: dict[str, str]) -> str:
       team = teams.get(change["service"])
       who = f"<!subteam^{team}>" if team else "Nobody is named for this."
       causes = "; ".join(" ".join([a["words"], *a["resources"]]) for a in change["activity"])
       cause = f"A possible cause: {safe(causes)}." if causes else "No cause was found."
       return f"{safe(change['title'])} cost {change['cost']} that day. Usually {change['usual']}. {cause} {who}"


   def safe(text: str) -> str:
       return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
   ```

3. New file `integrations/slack.py`. `post_once` looks for the message before it posts, so a check that
   runs again doesn't post twice. If it has found more by then, `update=True` puts that into the message that is there. Slack notifies nobody of an edit.

   ```python
   """Slack, through Cayu's connector: the one message a report posts."""

   from __future__ import annotations

   from datetime import UTC, datetime
   from typing import Any

   from cayu import CayuApp
   from cayu.connections import ConnectionCallError
   from cayu.connectors.slack import (
       MAX_SINGLE_MESSAGE_CHARACTERS,
       SlackClient,
       SlackError,
       SlackLookupIncomplete,
       SlackPostUnknown,
       connections_from_environment,
       post_once,
   )

   from configuration.finops import PAGE_URL, TEAMS, slack_channel
   from domain.slack import slack_text


   def declare_slack(app: CayuApp) -> None:
       """Name the connection, so that Cayu Cloud can offer to bind it."""

       if slack_channel():
           app.require_connection(
               "slack",
               connectors=["slack"],
               scopes=["chat:write", "channels:history"],
               description="Post the cost report to its channel.",
           )


   def slack_client() -> SlackClient | None:
       connections = connections_from_environment()
       return None if connections is None else SlackClient(connections)


   async def post_report(report: dict[str, Any], unsent: list[dict[str, str]]) -> None:
       """Post what earlier checks couldn't, then this day's report, each once. What doesn't get through stays
       in the report as it would have been posted, however often that happens, with the reason."""

       key = f"{report['account']}/{report['day']}"
       messages = unsent
       # A quiet day is only quiet when everything could be read and compared.
       if not report["sample"] and (report["changes"] or report["gaps"] or not report["compared"]):
           text = slack_text(report, PAGE_URL, MAX_SINGLE_MESSAGE_CHARACTERS, TEAMS)
           # It takes the place of what an earlier check of the same day couldn't post.
           messages = [*(message for message in unsent if message["key"] != key), {"text": text, "key": key, "day": report["day"]}]
       problems = [(message, await post(**message)) for message in messages]
       report["slack_unsent"] = [message for message, problem in problems if problem]
       report["slack_problem"] = next((problem for _, problem in problems if problem), None)


   async def post(text: str, *, key: str, day: str) -> str | None:
       channel = slack_channel()
       if channel is None:
           return None
       slack = slack_client()
       if slack is None:
           return "Slack isn't connected."
       # The message can't be older than the day it is about, so no more of the channel is read.
       since = datetime.fromisoformat(day).replace(tzinfo=UTC)
       try:
           await post_once(slack, channel, text, key=f"finops/{key}", since=since, unfurl_links=False, update=True)
       except (SlackError, SlackLookupIncomplete, SlackPostUnknown, ConnectionCallError, LookupError, ValueError) as error:
           return str(error)
       return None
   ```

4. In `operations/tasks.py`, replace the lines of `handle_daily` after `checked_on`. `latest` is in `operations/reports.py`.

   ```python
       unsent = ((await latest(app))["report"] or {}).get("slack_unsent") or []
       try:
           data = await read_account(AwsSettings.from_environment(), checked_on) if aws_is_configured() else sample_account()
           report = await run_daily(app, data)
       except Exception as error:
           # Whoever reads only Slack would take silence for "nothing changed".
           await post(f"The AWS cost check failed ({type(error).__name__}). There is no report this time.", key=f"failed/{checked_on}", day=str(checked_on))
           raise
       await post_report(report, unsent)
       await complete_managed_task(app.task_store, task, worker_id, report)
   ```

   Only a report can keep a message. If AWS and Slack fail in the same check, the page alone says that it failed.

5. In `app.py`, call `declare_slack(app)` after `register_agents(...)`.

6. In `web/src/agent/costs.tsx`, add `slack_problem: z.string().nullish()` to the report's schema, and in
   `Summary` show it as `explanation.problem` is shown, with "Not posted to Slack: " before it. Build the page.

7. **Approved savings in Slack instead of GitHub.** Only `tools/approved_saving.py` changes. Keep `saving_key` and `refusal`. Let `declare_connection` do nothing,
   as `declare_slack` does it, and drop its test. Let `destination` return
   `slack_channel()`, and `problem` say why Slack can't be reached (`await slack.call("auth.test")` asks it). Then a new tool, whose name replaces the old one:

   ```python
   class PostSaving(Tool):
       spec = ToolSpec(
           name="post_saving",
           description="Post one saving to Slack.",
           # The message carries a hidden key, so a repeat finds it instead of posting another.
           effect=ToolEffect.IDEMPOTENT,
           input_schema={
               "type": "object",
               "properties": {
                   "channel": {"type": "string", "minLength": 1},
                   "saving": {"type": "object"},
                   "asked": {"type": "string", "minLength": 1},
                   "text": {"type": "string", "minLength": 1},
               },
               "required": ["channel", "saving", "asked", "text"],
               "additionalProperties": False,
           },
           execution_profile_identity=ExecutionProfileBehaviorIdentity(
               name="finops.post_saving", behavior_version="1", implementation_version="1"
           ),
           max_terminal_payload_bytes=65536,
       )

       async def run(self, ctx: Any, args: dict[str, Any]) -> ToolResult:
           # It may have become one that must be left alone since it was asked about.
           if why := await refusal(args["saving"]):
               return ToolResult(content=why, is_error=True)
           slack = slack_client()
           if slack is None:
               return ToolResult(content="Slack isn't connected.", is_error=True)
           # It can't have been posted before it was asked about, so no more of the channel is read.
           since = datetime.fromisoformat(args["asked"]).replace(tzinfo=UTC)
           key = f"finops/saving/{saving_key(args['saving']['id'])}"
           posted = await post_once(slack, args["channel"], safe(args["text"]), key=key, since=since)
           return ToolResult(content="Posted.", structured={"ts": posted.ts})


   TOOL = PostSaving
   SHOWN = ("channel", "asked", "text")


   def arguments(where: str, saving: dict[str, Any], account: str) -> dict[str, Any]:
       text = f"{saving['title']} ({saving['estimate']})\n\n{issue_body(saving, account)}"
       return {"channel": where, "saving": saving, "asked": datetime.now(UTC).date().isoformat(), "text": text}
   ```

   `issue_body` (`domain/report.py`) writes GitHub's bold, `**`. Slack's is `*`. Then change the words that say "issue": the page, the last rule in
   `prompts/agent.py`, the README. The tests of approvals look for GitHub issues: let them look at `FakeSlack().posts`.

## Test without an account

`cayu.connectors.slack.testing.FakeSlack` answers like Slack. In `tests/test_slack.py`:

```python
import asyncio

import pytest
from cayu.connectors.slack.testing import FakeSlack

from domain.account import parse_account
from domain.report import build_report
from domain.slack import slack_text
from integrations import slack
from sample.account import sample_account


@pytest.fixture
def report():
    made = build_report(parse_account(sample_account())) | {"explanation": None, "sample": False}
    return made | {"savings": [{**s, "proposal": None} for s in made["savings"]]}


def test_a_day_is_posted_once(monkeypatch, report):
    fake = FakeSlack()
    channel = fake.add_channel("costs")
    monkeypatch.setenv("FINOPS_SLACK_CHANNEL", channel.id)
    monkeypatch.setattr(slack, "slack_client", fake.client)
    for _ in range(2):
        asyncio.run(slack.post_report(report, []))
    assert report["slack_unsent"] == [] and report["slack_problem"] is None
    [post] = fake.posts
    assert report["changes"][0]["cost"] in post.text and not fake.unanswered


def test_a_check_done_again_that_found_more_says_so_in_the_same_message(monkeypatch, report):
    """Its worker may have died between posting and saving, and the second read may find something new."""

    fake = FakeSlack()
    channel = fake.add_channel("costs")
    monkeypatch.setenv("FINOPS_SLACK_CHANNEL", channel.id)
    monkeypatch.setattr(slack, "slack_client", fake.client)
    more = report | {"changes": [*report["changes"], report["changes"][0] | {"title": "Found later"}]}
    for again in (report, more, more):
        asyncio.run(slack.post_report(again, []))
        assert again["slack_unsent"] == []
    [message] = channel.messages
    assert "Found later" in message["text"] and not fake.unanswered


def test_what_cannot_be_posted_is_kept_over_quiet_days_until_it_can(monkeypatch, report):
    fake = FakeSlack()
    monkeypatch.setenv("FINOPS_SLACK_CHANNEL", fake.add_channel("costs").id)
    monkeypatch.setattr(slack, "slack_client", lambda: None)
    days = [report, report | {"day": "2026-03-13", "changes": []}, report | {"day": "2026-03-14", "sample": True}]
    unsent = []
    for day in days:
        asyncio.run(slack.post_report(day, unsent))
        unsent = day["slack_unsent"]
        assert len(unsent) == 1 and day["slack_problem"] == "Slack isn't connected."
    monkeypatch.setattr(slack, "slack_client", fake.client)
    last = report | {"day": "2026-03-15", "changes": []}
    asyncio.run(slack.post_report(last, unsent))
    [post] = fake.posts
    assert report["changes"][0]["cost"] in post.text and last["slack_unsent"] == []


def test_a_quiet_day_that_could_not_be_read_is_not_silent(monkeypatch, report):
    fake = FakeSlack()
    monkeypatch.setenv("FINOPS_SLACK_CHANNEL", fake.add_channel("costs").id)
    monkeypatch.setattr(slack, "slack_client", fake.client)
    asyncio.run(slack.post_report(report | {"changes": [], "gaps": ["events in us-east-1: AccessDenied"]}, []))
    [post] = fake.posts
    assert "in what could be read" in post.text and "AccessDenied" in post.text


def test_only_the_list_decides_who_is_mentioned(report):
    text = slack_text(report, "", 4000, {})
    assert "Nobody is named for this" in text and "nat-sample1" in text
    assert "<!subteam^S1>" in slack_text(report, "", 4000, {report["changes"][0]["service"]: "S1"})


def test_a_name_cannot_mention_the_channel_and_the_link_survives_a_long_text(report):
    long = report | {"explanation": {"text": "<!channel>\n" + "a long line\n" * 500}}
    text = slack_text(long, "https://example.com", 4000, {})
    assert "<!channel>" not in text and len(text) <= 4000
    assert text.endswith("<https://example.com|Open the report>")
```

## Check with the real one

Connect AWS first, with no channel set, and look at the report on the page. Setting the channel is what starts the posts: from then on the
next check posts, at `SCHEDULE` or when someone chooses **Check now**. Say so, and ask for a yes. Use a test channel. Check a
day with a change twice: there must be one message. Open its link from another computer.

On Cayu Cloud there is no token to set. An admin runs `uv run cayu cloud connections add slack --name team-slack`, then
`uv run cayu cloud connections bind slack team-slack --application YOUR_APPLICATION --scope chat:write --scope channels:history`.
