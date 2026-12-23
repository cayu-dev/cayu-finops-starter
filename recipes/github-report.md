# Keep a daily report on GitHub

Use this when the team lives in GitHub. One issue is kept up to date, so nobody gets a new one every day.

**Ask first:** which repository, who can read it, and whether amounts may stand there. Naming the repository is the owner's approval for this
one issue, so say that in the README.

1. The repository is `github_repository()`, or a variable of its own in `configuration/finops.py` if it should be another one.
2. Write the text in a new file in `domain/`, from the report. Put names from AWS in backticks, so that a name can't mention anyone. Name what is in
   `report["gaps"]`, and never write that nothing changed or can be saved without "in what could be read" while there are any.
3. In `handle_daily` (`operations/tasks.py`), before `complete_managed_task` and not when `report["sample"]` is true:

   ```python
   github = github_client()  # from tools.approved_saving
   login = await github.login()
   issue = await file_issue_once(github, repository, "AWS costs", "One comment, kept up to date.", Marker("finops:report"), login=login)
   await comment_once(github, repository, issue.number, text, Marker("finops:report:latest"), login=login, update=True)
   ```

   `file_issue_once`, `comment_once` and `Marker` are in `cayu.connectors.github`. They find what they wrote before by a hidden marker, so
   running again writes nothing new. For one comment a day, put `report["day"]` in the second marker's key. A day that
   couldn't be posted then has to be kept, as step 3 and 4 of `recipes/slack.md` do.
4. `github_client()` is `None` when GitHub isn't connected. Catch `GitHubError` and `ConnectionCallError`, as `problem` in that file does, and keep the reason in the
   report. A failed post must not lose the report.

5. On Cayu Cloud this goes through the README's connection, and needs nothing more in the same repository. For another one, bind it again and name both: each
   with its own `--repository`, and the same scopes. A new binding replaces the old one.

**Test:** the `github` fixture in `tests/conftest.py`. Run it twice and look at `issues` and the issue's comments: one of each.

**With the real one:** look at the figures on the page first, with these lines not yet added. Then ask before the first post. Use a test repository, and run a check twice.
