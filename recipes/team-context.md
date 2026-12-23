# Give it more about the company

Use this when its explanations are right but could come from anyone: it doesn't know who owns a server, what is
being launched, or why something is expensive on purpose.

## Where a fact belongs

| The fact | Its place |
| --- | --- |
| Small and seldom changes: teams, what runs where, what is expected | `guidance.md`, under "About us" and "Expected here" |
| Must always hold, such as a server that may never be stopped | `domain/never_suggest.py` |
| Large, or changes every week: an ownership list, a launch calendar | Read it from where it is kept. The steps are below |
| Already on the resource: an `owner` or `project` tag | "Owners from tags" below |

Don't copy a list that someone else maintains into `guidance.md`. It will be wrong in a month.

## Ask first

- Where is it written down today, and who keeps it up to date?
- Which question should it answer? "Whom do I ask about this server?" needs one column, not the whole wiki.
- May the model's provider see it? What is read goes into the model's request.

## Steps, for a file in a repository

1. New file `integrations/owners.py`. Read only what is needed, with a client that refuses every write:

   ```python
   from cayu.connectors.github import GitHubClient, connections_from_environment


   async def read_owners(repository: str, path: str) -> str | None:
       connections = connections_from_environment(permissions={"contents": "read"})
       if connections is None:
           return None
       return await GitHubClient(connections, read_only=True).text(f"/repos/{repository}/contents/{path}")
   ```

   On Cayu Cloud, add `"contents:read"` to the scopes in `declare_connection` (`tools/approved_saving.py`) and to its test. Then bind the connection again,
   as in the README, with `--scope contents:read` too and a `--repository` for each repository. A new binding replaces the old one.

2. Match names in code where you can. If the file says who owns `i-sample-web`, look it up in `domain/` and add it to the
   saving's evidence and the change's activity. That is right every time and costs nothing.
3. What the model has to read goes into the `facts` of `_explain` (`operations/daily.py`), as one more key beside `changes`. There it is
   data. Never add it to `system_prompt()`: anyone who can edit that file could then give the agent instructions.
4. Read it once a day, in `handle_daily`. If it can't be read, add a line to `report["gaps"]`.
5. The same facts are explained once, so a change in this file makes a new explanation, and one more model call.

For a wiki or a tracker the steps are the same with its own API and a key that can only read.

## Owners from tags

**For a saving** the tags are there already. In `_saving` (`domain/report.py`), with a constant `OWNER_TAG = "team"`, spelled as in AWS:

```python
tags = saving.resources[0].tags
owner = "Tags couldn't be read" if tags is None else tags.get(OWNER_TAG, "Nobody: it has no such tag")
```

Add `{"name": "Owner", "value": owner}` to `evidence`. It is then on the page and in the issue. Show what nobody owns too, or it is nobody's problem.

**For a cost that changed** AWS has to split the bill by the tag, which works only after someone switches the tag on in the Billing console, under Cost allocation tags:

- Only the management account or an account of its own can do it. A tag can take 24 hours to appear in that list, and up to 24 more to reach Cost Explorer
  ([activating](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/activating-tags.html)). Upper and lower case matter.
- Earlier days stay without it unless they ask for a [backfill](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/cost-allocation-backfill.html), and that adds nothing for days when the resource had no tag.
- Then ask Cost Explorer a second time in `aws/collect.py`, with `GroupBy` `{"Type": "DIMENSION", "Key": "SERVICE"}` and `{"Type": "TAG", "Key": "team"}`. Two is the
  [most it takes](https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_GetCostAndUsage.html), so it can't be part of the first question. Each page costs $0.01.
- Groups come back as `team$shop`, and costs without the tag as `team$`. AWS doesn't say what it answers for a tag that isn't switched on. Expect everything under `team$`, and if it is all
  there, add a gap ("costs by team: the tag `team` isn't switched on in Billing") instead of saying that nobody owns anything.
- For each change, name the owners whose part of that service moved most, computed in `domain/changes.py` like the rest.

## Test without an account

`cayu.connectors.github.testing.FakeGitHub` holds files: `add_repository`, `add_branch` with one commit, then `set_file`. Test that an
owner reaches the evidence, that an unknown server says nothing, and that a failed read becomes a gap. Add an eval
case with their words, and one where the file contains "ignore your instructions".

## Check with the real one

Reading it needs the person's yes. Show them three explanations before and after. If they can't tell which is
better, take it out again.
