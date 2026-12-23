# Change what waits for a person

Today one action exists, opening an issue, and a person approves each one. Use this to send approved savings elsewhere, to add an
action, to let some through without asking, or to take approvals out.

## Ask first

- What should happen after an approval, where, and can it be undone?
- Who approves? Anyone who may change things in this app can answer the Inbox. In a company of one, ask whether they want to be asked at all.
- For letting some through: which kind exactly, and what is the worst one that could slip in?

## Send approved savings somewhere else

Everything about the place is in `tools/approved_saving.py`: `declare_connection`, `destination`, `problem`, `arguments`, `TOOL` and `SHOWN`. Write
those for the new place, and the rest follows. Keep `refusal`, and let the new tool call it first, as the old one does: a rule or a tag may be newer than the
question. Then change the words on the page, in the last rule of `prompts/agent.py` and in the README. Step 7 of
`recipes/slack.md` is a full example.

The tool must be safe to run twice: look for what it made before, or use a key the other service checks. Everything it sends must be in its arguments, and in `SHOWN`,
because a person approves what they can see.

## Add an action a person approves

`recipes/pull-request.md` is a full example. Any action takes the same steps:

1. A tool in `tools/`, like the one in `tools/approved_saving.py`. If it is about a saving, it calls `refusal` first.
2. Add it to `proposal_tools` in `agents/registration.py`. The model is never offered these. Code proposes them.
3. Add its name to `external_effect_tool_names` in `tools/registration.py`. Then every call waits for a person.
4. Add its name and the arguments to show to `shown` in `policies/review.py`.
5. Propose it from `operations/daily.py` with `app.propose_tool_call`, as `_propose` does. The session's name decides what counts as
   the same question, so build it from what the action is about, never from the day.

Don't add an action that changes AWS. The agent's access can only read, and that is why it can be trusted with an
account. Let an issue, a pull request or a person make the change.

**When you change a tool that people approve,** raise its `behavior_version`. Cayu then refuses approvals of the old one, and the next check asks again.
Otherwise someone could approve one thing and get another.

## Let some issues through without asking

An issue is easy to close, so this is a small risk. The other side is noise: people stop reading a repository that
fills up by itself. Names from AWS reach the issue without anyone having looked at them.

1. In `configuration/finops.py`, a constant named by kind, the words in `domain/savings.py`:

   ```python
   # Kinds of savings whose issue is opened without asking. Leftovers are cheap to be wrong about.
   OPEN_WITHOUT_ASKING = {"leftover"}
   ```

2. In `_propose` (`operations/daily.py`), where `outcome is None` and `arguments` are ready, before `propose_tool_call`:

   ```python
           if saving["kind"] in OPEN_WITHOUT_ASKING:
               done = await approved_saving.TOOL().run(None, arguments)
               opened = done.structured or {}
               return {"session_id": session_id, "status": "completed" if opened else "failed", "reason": None if opened else done.content, "url": opened.get("url")}
   ```

   The issue has a hidden marker, so tomorrow's check finds it, open or closed, and opens no other. A saving someone has already
   declined keeps that answer, because its question is found first. Catch `GitHubError`, so that one failure doesn't
   stop the report.
3. Three checks stay in front of it by themselves: `find_savings` has left out what must never be suggested, the tool looks again, and `run_daily` calls `_propose` only for a real account.
4. On the page "Approved" is then wrong for these. Give them a status of their own in `answers` (`web/src/agent/costs.tsx`).
5. Say in the README which kinds are opened without asking.

Never do this for something that deletes, buys, or can't be undone.

## Take approvals out

For someone who only wants to be told. Savings are then shown and nothing is ever sent for them.

1. Delete `tools/approved_saving.py`, `policies/review.py` with its line in `app.py`, and `tests/test_approvals.py`. Move `saving_key` to
   `operations/daily.py`: the explanation's session is named with it. Delete what only served the last look: `tags_now` in `integrations/aws.py` and in
   `aws/collect.py`, `saving_from` in `domain/savings.py`, `low`, `high` and `resources` in `_saving` (`domain/report.py`), and their tests.
2. In `operations/daily.py`, delete `_was_never_asked` and everything after it, `ANSWERED_OR_WAITING`, and from `run_daily` everything about
   the destination, proposals and what is taken back. In `operations/reports.py`, delete `_answer`, `standing`, `OPEN` and the lines that call it.
3. In `agents/registration.py`, drop `proposal_tools` and `declare_connection`. In `tools/registration.py`, let `external_effect_tool_names` return `()`.
4. Take `FINOPS_GITHUB_REPOSITORY` and `GITHUB_TOKEN` out of `configuration/finops.py` and `.env.example`, and the GitHub parts out of the README.
5. On the page, delete `proposal`, `destination`, `destination_problem`, `answers` and what uses them. In `prompts/agent.py`, change the last rule.
6. In `tests/conftest.py`, delete `github`, `shown` and `decide`. In `tests/test_costs_page.py`, drop the lines about proposals and the test of an older
   report: only the page reads its shape now, and `web/e2e/costs.spec.ts` tests that. In `tests/test_budget.py`, keep what is about the budget and drop what counts questions.

## Test without an account

`tests/test_approvals.py` has it all, and `tests/conftest.py` the helpers: the `github` fixture, `decide` to answer a question, and `shown` for what the person sees.
`test_the_review_leaves_nothing_out` checks every tool that is proposed, also a new one: the person has to see all its arguments but `saving`.
Test that nothing happens before the approval, that running twice does it once, that a decline is kept, and that made-up
data proposes nothing. For issues let through, test that the other kinds still wait.

## Check with the real one

Ask first. Use a test repository. Approve one, decline one, and run a check again: nothing may be asked or opened twice.
