# FinOps starter

An agent that watches cloud costs. Once a day it says what changed on your AWS bill and why, and suggests what you could
save. You approve a suggestion and it opens a GitHub issue. It never changes AWS.

This is a template built on [Cayu](https://github.com/cayu-dev/cayu). It works, on a made-up company. What is waste and what is normal differ
at every company, so you make it yours with a coding agent.

## Make it yours

Paste this into Claude Code or Codex, in an empty folder:

```text
Help me build an agent that watches our cloud costs, starting from this template:
https://github.com/cayu-dev/cayu-finops-starter

1. Clone it into a new folder and read AGENTS.md.
2. Run it on its made-up data and show me what it does.
3. Ask me about us, a few questions at a time: what we run and who owns it, what counts as waste for us, what we would never touch, and where the results should go.
4. Agree a short plan with me. Then change the guidance, code, tests and evals to fit us, and take out what we don't need.
5. Show me the result, and tell me what is still missing.

Ask me before you connect a real account, spend money on a model or deploy anything. Never ask me to paste a key into this chat.
```

## See it work first

You need [uv](https://docs.astral.sh/uv/), and no account or key.

<!-- new-user-test: setup -->
```bash
uv sync
```

<!-- new-user-test: serve http://127.0.0.1:8000/costs -->
```bash
uv run cayu serve --identity-proxy
```

In a second terminal, start the worker, which does the checks:

<!-- new-user-test: skip runs until you stop it -->
```bash
uv run cayu worker finops
```

Open <http://127.0.0.1:8000/costs> and choose **Check now**.

## How it works, and why

1. **Read the account in a sandbox.** The sandbox has no real key and can reach only AWS, so even a script the model wrote can't leak or change anything.
2. **Compute every figure in code.** A model that does sums is sometimes wrong, and nobody trusts a cost report after one wrong figure.
   A cost counts as changed when it leaves its range of the two weeks before.
3. **Let the model explain.** It gets the figures, what was created or resized around then, and your `guidance.md`. On a day when nothing changed it isn't called.
4. **Ask a person.** Each saving waits in the Inbox, showing the exact issue. Advice can't know that an idle server is your standby.
5. **Remember the answer.** A declined saving isn't suggested again. What AWS refused to show is listed as missing, never left out quietly.

## What you'll probably change, and what to keep

- **Change** `guidance.md` (what matters, what is normal, who owns what), `domain/never_suggest.py` (what it must never suggest), the
  checks for waste in `domain/savings.py`, the made-up data, and where results go. [`recipes/`](recipes) has
  steps for Slack, email, pull requests, Google Cloud or Azure, and more.
- **Keep** the read-only access, the sandbox, figures computed in code, the approval and the budget. [`AGENTS.md`](AGENTS.md) gives the reasons.

## Connect your own accounts

Copy `.env.example` to `.env`, switch on the lines you need, and add `--env-file .env` after `uv run` in both commands above. Both need the same file, or nothing can be approved.

1. **AWS.** Set `FINOPS_REGIONS`. To look around, your AWS CLI login is enough. For anything lasting, make a read-only role:

   ```bash
   aws cloudformation deploy --stack-name finops-agent --template-file aws/role.json \
     --capabilities CAPABILITY_IAM --parameter-overrides ExternalId=A_LONG_RANDOM_TEXT
   ```

   Set `FINOPS_ROLE_ARN` to its `RoleArn` and `FINOPS_EXTERNAL_ID` to your text. Make an access key for the user it
   created, which can only use the role, and set `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`.
   Advice on idle and oversized servers needs Compute Optimizer, switched on once in the AWS console.
2. **Docker** has to be running, for the sandbox. Cayu Cloud has its own.
3. **A model,** if you want one. Set `CAYU_PROVIDER` and its key. Without one you still get the figures and possible causes.
4. **GitHub.** Once the figures look right, set `FINOPS_GITHUB_REPOSITORY` and a `GITHUB_TOKEN` that can write issues there. Without them, suggestions are only shown.
   Cayu Cloud doesn't use the token: [connect GitHub there](#put-it-on-cayu-cloud).

## What it costs

The model is called on days when something changed, and when you ask something. With `FINOPS_MONTHLY_BUDGET_USD` set, it stops at that amount until
the next month: figures go on, explanations and new questions don't. With a budget set, a model Cayu has no price for isn't called at all. AWS charges $0.01 for each page of
Cost Explorer's answers. A check asks two questions, and a long bill has more pages.

## What it can and can't do

It finds unattached disks, idle and oversized servers and databases, unused addresses, leftover snapshots and Savings Plans.
Idle clusters and caches are only listed as left out: stopping one can affect others that weren't looked at. For the rest, a tag protects what it is on:
the tags of a database's backups, of a service's tasks, or of the server a disk belongs to aren't read. Savings Plans appear once AWS has worked out advice for the account.
A cause it names is possible, not proven. It can't change, stop or delete anything in AWS, and it can't open an issue nobody approved.

## Put it on Cayu Cloud

<!-- new-user-test: skip needs a Cayu Cloud account -->
```bash
uv run cayu cloud login
uv run cayu cloud deploy .
```

It starts with the made-up company and a model from Cloud. Set the rest with `uv run cayu cloud env set NAME=VALUE --application cayu-finops-starter`,
and keys from a file with `--secret --value-file PATH`.

For issues, connect a GitHub App of yours that is installed on the repository and may read and write its issues. Put its private key in `data/`, which Git ignores.
Then name the repository:

<!-- new-user-test: skip needs a Cayu Cloud account and a GitHub App -->
```bash
uv run cayu cloud connections add github-app --name team-github \
  --credential app_id=YOUR_APP_ID --credential private_key=@data/app.private-key.pem
uv run cayu cloud connections bind github team-github --application cayu-finops-starter \
  --repository example/infra --scope issues:write --scope metadata:read
uv run cayu cloud env set FINOPS_GITHUB_REPOSITORY=example/infra --application cayu-finops-starter
```

If `bind` says that it waits for an admin, nothing is connected until they approve it.

## Checks

<!-- new-user-test: check -->
```bash
uv run pytest -q
uv run cayu check --fail-on warning
uv run cayu eval run
```

Licensed under [Apache 2.0](LICENSE).
