# Send the report by email

Use this for people who read neither Slack nor a page, such as finance.

## Ask first

- To whom, and how often? A mail every day is soon ignored. `recipes/weekly.md` makes it one a week.
- Do they want a mail when nothing changed? It also shows that the agent still runs. For a weekly mail, suggest yes.
- What do they send mail with? An SMTP server that takes a user and a password works. Ask for its host, port and user, and have them put the
  password in `.env`. Microsoft 365 is turning that off by default: read its current documentation first.
- Is it all right that amounts and resource names leave in a mail?
- Where does the agent run, and is that computer on at that hour? A check it missed runs when it is next on.
- Do they want the page at all? If not, it can stay as a preview of the mail, or `web/`, `integrations/http/costs.py` and their tests can go.
  Approving needs Cayu's Inbox, so without a page also see "Take approvals out" in `recipes/approval.md`.

## Steps

1. In `configuration/finops.py`, add constants `MAIL_TO`, `MAIL_FROM`, `SMTP_HOST`, `SMTP_PORT`, and `MAIL_WHEN_QUIET = True`. Only the login comes
   from the environment: `FINOPS_SMTP_USER` and `FINOPS_SMTP_PASSWORD`, in `.env.example` too.
2. New file `integrations/email.py` with `def send(subject: str, text: str) -> None`. Use Python's own `smtplib` and
   `email.message.EmailMessage`, with TLS and a timeout. Pass `context=ssl.create_default_context()` to `SMTP_SSL` (port 465) or `starttls` (port 587, before the login): without it, `smtplib` doesn't
   check which server answers, and would hand it the login. Test that. `send_message` returns whom the server refused, and raises only when it refused everyone: raise when anyone
   was refused. Send plain text, never HTML you build by hand.
3. New file `domain/mail.py`, the text. It says everything without a model too.

   ```python
   """The report as a plain text mail."""

   from __future__ import annotations

   from typing import Any


   def mail(report: dict[str, Any]) -> tuple[str, str]:
       """The subject and the text."""

       changes, savings = report["changes"], report["savings"]
       if not report["compared"]:
           subject = "AWS costs: nothing to compare with"
       else:
           quiet = "nothing unusual in what could be read" if report["gaps"] else "nothing unusual"
           subject = f"AWS costs: {len(changes)} changed" if changes else f"AWS costs: {quiet}"
       parts = [f"{report['account']}, up to {report['day']}."]
       if report["month"]:
           parts.append(f"A usual month costs {report['month']['usual']}.")
       if words := (report["explanation"] or {}).get("text"):
           parts.append(words)
       else:
           parts += [_change(change) for change in changes]
       if savings:
           parts.append("\n".join(["What you could save:", *(f"- {s['title']}: {s['estimate']}" for s in savings)]))
       if report["gaps"]:
           parts.append("Couldn't be read, so it is missing here: " + "; ".join(report["gaps"]))
       return subject, "\n\n".join(parts)


   def _change(change: dict[str, Any]) -> str:
       causes = [f"{a['words']} ({', '.join(a['resources'])})" if a["resources"] else a["words"] for a in change["activity"]]
       cause = f"A possible cause: {'; '.join(causes)}." if causes else "No cause was found."
       return f"{change['title']} cost {change['cost']}. Usually {change['usual']}. {cause}"
   ```

4. In `operations/tasks.py`, replace the lines of `handle_daily` after `checked_on`. Import `asyncio`, `hashlib`, `logging`, `task_steps` (from `cayu.tasks`),
   `latest`, `mail`, `send` and `MAIL_WHEN_QUIET`.

   ```python
       # Only the schedule sends. A mail server can't be asked what it sent, so a check started by hand would send again.
       sends = occurrence is not None and aws_is_configured()
       unsent = ((await latest(app))["report"] or {}).get("mail_unsent")
       try:
           data = await read_account(AwsSettings.from_environment(), checked_on) if aws_is_configured() else sample_account()
           report = await run_daily(app, data)
       except Exception as error:
           if sends:
               # Whoever reads only mail would take silence for "nothing changed".
               await _mail(app, task, "AWS costs: the check failed", f"There is no report this time ({type(error).__name__}). The worker's log says more.")
           raise
       if sends and not report["sample"] and (report["changes"] or report["gaps"] or not report["compared"] or unsent or MAIL_WHEN_QUIET):
           subject, text = mail(report)
           if unsent:
               subject += ", and an earlier report"
               text += f"\n\nAn earlier report may not have reached you in full. It said:\n\n{unsent}"
           unsent = None if await _mail(app, task, subject, text) else text
       # Kept until a mail gets through, for the next one to repeat.
       report["mail_unsent"] = unsent
       await complete_managed_task(app.task_store, task, worker_id, report)


   async def _mail(app: CayuApp, task: Task, subject: str, text: str) -> bool:
       """Send at most once for a task, and say whether this text went out. After a crash in between, one mail
       missing is better than two."""

       # Not the text itself: a saved step has room for 256 KiB only, and a mail that went out would count as failed.
       this = hashlib.sha256(text.encode()).hexdigest()

       async def act(claim: object) -> str:
           await asyncio.to_thread(send, subject, text)
           return this

       try:
           sent = await task_steps(app.task_step_store, task).act_once("mail", act)
       except Exception as error:
           logging.getLogger(__name__).warning("The mail may not have been sent: %s", type(error).__name__)
           return False
       # A check done again, because its worker died after sending, may have found more than its mail said.
       return sent == this
   ```

   Only a report can keep a mail. If AWS and the mail server fail in the same check, the page alone says that it failed.

5. On the page, add `mail_unsent: z.string().nullish()` to the report's schema and say so in `Summary` when it is there.

A worker that isn't running sends nothing, not even that it failed. Tell them to ask when a mail they expect doesn't come. That
is one more reason to mail in quiet weeks.

## Test without an account

Replace `send` and `read_account` in `operations.tasks`. A scheduled check is a task with an occurrence:
`test_a_late_check_judges_the_day_it_was_meant_for` (`tests/test_schedule.py`) makes one with `occurrence_request`. Give the series a start in the past.
The in-memory stores keep no steps. Give `an_app` (`tests/conftest.py`) the `session_store` and `task_store` of
`open_application_stores(None, sqlite_path=tmp_path / "cayu.db")`, from `cayu.storage`.

Test that a scheduled check sends once, that one started by hand and the made-up company don't, that a failed read sends the
failure and still fails, that a check done again after its mail went out sends no second one and keeps what it found since, and that a mail that didn't go is repeated in the next that does, also when two fail and the days
after are quiet.

## Check with the real one

**Check now** sends nothing, so look at the real figures first. The first mail goes out at the next `SCHEDULE`: tell them when that is, and
ask for a yes. Set `MAIL_TO` to the person you are working with first. To see one now, set `SCHEDULE` a few minutes ahead
and restart the worker. On Cayu Cloud, check that the mail server can be reached from there.
