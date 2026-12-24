# Changes

Each version says what changed and how to bring it into a copy you have already made.

## 0.1.2

- The template uses Cayu 0.33.0. Its own code hasn't changed.
- When you approve something, the whole text now stands in its place. A long one was split into pieces before.

### In your copy

1. Move to Cayu 0.33.0 as `AGENTS.md` says under "To follow a newer Cayu". What waits for your approval then still waits, and can be approved as before. If you had
   an approval open meanwhile, open it again before you decide.

## 0.1.1

- An explanation that failed, because of a wrong key, a spent budget or an outage, was kept as the answer for the whole day, and **Check now** couldn't change that.
  Now each check tries once more until one works. One that was cut off goes on where it stopped.
- On Cayu Cloud nothing said how to connect GitHub, and `GITHUB_TOKEN` does nothing there. The README has the commands, and the agent tells Cloud what the
  connection needs. The recipes for pull requests, a report on GitHub and team context say what they need on top.
- When AWS had no costs yet for the last day, every service seemed to have dropped to $0. Now nothing is compared, and the report says which day is missing.
- An idle DynamoDB table was left out because its tags weren't looked up. Now they are. Idle ElastiCache, MemoryDB, DocumentDB, WorkSpaces and SageMaker resources stay
  left out, since stopping one can take others with it that have tags of their own. The page says so now, instead of "Its tags couldn't be read".
- With a role, on a machine that has no AWS region set, AWS was asked for the login at its global address. AWS documents that such a login isn't valid in regions that
  have to be switched on first, such as Hong Kong. Now `us-east-1` is asked. A region that is set is used as before.
- Of the advice on Savings Plans only the first page was read. Now every page is.
- The recipes for Slack and email: when a worker was lost after sending, what the repeated check found on top was marked as told. Slack's message is now
  updated, and the next mail brings the rest.
- The recipe for another cloud: Google's query used names that BigQuery finds ambiguous, one role was missing, and Azure's further pages weren't mentioned.
- The test that a person sees everything an approval sends covers every tool that is proposed, not only the first.
- The README says that with a budget set, a model without a known price isn't called.

### In your copy

1. `operations/daily.py`: take over `_answer`, the `try` in `_explain` that calls it, the line `logger = ...` and the imports.
2. `domain/changes.py`: take over `can_compare`. `domain/report.py`: take over `_gaps`, and in `build_report` write `"gaps": _gaps(account)`.
3. `domain/never_suggest.py`: take over `TAKES_OTHERS` and `why_never`. Keep your own two lists, and any condition you added to `why_never`.
4. `aws/collect.py`: take over `plans` and `TAGGED`. `domain/savings.py`: take over `KINDS`.
5. `integrations/aws.py`: in `credentials`, give the `sts` client `region_name=session.region_name or collect.BILLING_REGION`.
6. `policies/review.py`: take over `shown` and `build_review_policy`. If you added a tool that people approve, put its line in `shown`.
7. If approved savings go to GitHub: in `tools/approved_saving.py`, take over `declare_connection` and the import of `CayuApp`. In `agents/registration.py`, import it and
   call `declare_connection(app)` in `register_agents`, before `app.register_agent`. On Cayu Cloud, then follow the README's "Put it on Cayu Cloud".
8. `.gitignore`: add `*.pem`.
9. If you post to Slack, compare `integrations/slack.py` with the recipe. If you send mail, compare `_mail` in `operations/tasks.py`.
10. If you kept the page, take over the line about the last bar in `web/src/agent/costs.tsx` and build it.
11. Take over the tests: `tests/conftest.py` (`choose`), `test_daily.py`, `test_costs.py`, `test_aws_read.py`, `test_whole_read.py`, `test_budget.py` and
    `test_approvals.py`. If you changed them, take over the new tests and those that no longer pass, but not the one about the connection if you skipped step 7.
    Then restart the page and the worker together.

## 0.1.0

The first version.
