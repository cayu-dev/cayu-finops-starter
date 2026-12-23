"""One day's report: what changed, in words, and each saving proposed once."""

from __future__ import annotations

import json
import logging
from typing import Any

from cayu import CayuApp, Message, ResumeRequest, RunOutcome, RunRequest
from cayu.approvals import ToolCallProposalOutcome, ToolCallProposalStatus
from cayu.events import EventType
from cayu.sessions import (
    RunOnceSessionNotFinished,
    SessionExecutionInProgress,
    SessionQuery,
    SessionStatus,
    SessionStatusConflict,
    run_once,
)
from cayu.tools import ToolCapabilityCeiling

from agents.agent import AGENT
from configuration.finops import scripts_are_allowed
from domain.account import parse_account
from domain.report import build_report
from operations.reports import standing
from tools import approved_saving
from tools.approved_saving import saving_key

logger = logging.getLogger(__name__)
# A script, and the tool that reads the rest of a long output.
SCRIPTS = ("run_aws_script", "read_file")
ANSWERED_OR_WAITING = (
    ToolCallProposalStatus.PENDING_APPROVAL,
    # Approved, and being sent.
    ToolCallProposalStatus.UNSETTLED,
    ToolCallProposalStatus.COMPLETED,
    ToolCallProposalStatus.DENIED,
)


# How it reads is for `guidance.md`. The page, and the mail and Slack recipes, show the answer as it is, so Markdown would show as signs.
EXPLAIN = """\
Explain these cost changes. Your answer is shown as plain text: write sentences, without headings, tables, lists, bold or any other Markdown."""


async def run_daily(app: CayuApp, data: dict[str, Any]) -> dict[str, Any]:
    """One day's report from what was read. Running it again for the same day repeats nothing that worked."""

    report = build_report(parse_account(data))
    # Only a reader of a real account says `real`, so data that says nothing counts as made up. Nothing
    # made up may leave: whatever sends a report looks here first.
    report["sample"] = data.get("real") is not True
    report["explanation"] = await _explain(app, report, data) if report["changes"] else None
    where = None if report["sample"] else approved_saving.destination()
    report["destination"] = where
    # An approval nobody can carry out isn't asked for.
    report["destination_problem"] = await approved_saving.problem() if where else None
    if report["destination_problem"]:
        where = None
    # First, so that nothing this report doesn't stand behind can be approved while the rest is asked.
    await _withdraw_all_but(app, set() if report["sample"] else {saving["id"] for saving in report["savings"]})
    for saving in report["savings"]:
        saving["proposal"] = await _propose(app, where, saving, report["account"]) if where else None
    return report


async def _explain(app: CayuApp, report: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """The model's words for the changes. The report stands without them, so a model that can't
    be reached or a spent budget leaves a reason in their place."""

    # The stand-in for a model while none is chosen (`configuration/providers.py`).
    if app.get_provider(None).name == "unconfigured":
        if report["sample"]:
            return {"text": data.get("explanation"), "problem": "A person wrote this example. Connect a model, and it writes this about your own costs."}
        return {"text": None, "problem": "No model is connected yet, so nobody has put this into words. The figures don't need one."}
    facts = json.dumps({key: report[key] for key in ("day", "month", "changes", "gaps")})
    request = RunRequest(
        agent_name=AGENT.name,
        # Named after what the model is told: the same is explained once, other facts or guidance again. The
        # prompt is the one this agent started with, not what `guidance.md` says by now. `_answer` adds a number for a new try.
        session_id=f"daily-{report['day']}-{saving_key(report['account'] + EXPLAIN + facts + app.get_agent(AGENT.name).spec.system_prompt)}",
        messages=[Message.text("user", f"{EXPLAIN}\n\n{facts}")],
        # Nobody is there to answer a question, so it is offered nothing that waits for one.
        tool_capability_ceiling=ToolCapabilityCeiling(tool_names=SCRIPTS if scripts_are_allowed() else ()),
    )
    try:
        outcome = await _answer(app, request)
    except (RunOnceSessionNotFinished, SessionExecutionInProgress):
        return {"text": None, "problem": "The explanation was interrupted. The next check of this day goes on with it."}
    if not outcome.ok:
        # A reached budget says so in its own event.
        limits = [event.payload.get("message") for event in outcome.events if event.type == EventType.SESSION_LIMIT_REACHED]
        reason = outcome.error or (limits[-1] if limits else None) or outcome.status.value
        return {"text": None, "problem": f"No explanation: {reason}"}
    return {"text": outcome.final_text, "problem": None}


async def _answer(app: CayuApp, request: RunRequest) -> RunOutcome:
    """The answer an earlier check got, if one did. Otherwise one new try and no more, so a model that keeps
    failing is asked once a check. A try that was cut off goes on where it stopped, with what it has paid for."""

    first, attempt, cut_off = request.session_id, 1, None
    while await app.session_store.load(request.session_id) is not None:
        try:
            outcome = await run_once(app, request)
            if outcome.ok:
                return outcome
            stopped = outcome.status is SessionStatus.INTERRUPTED
        except RunOnceSessionNotFinished:
            # Its worker died.
            stopped = True
        cut_off = request.session_id if stopped else None
        attempt += 1
        request = request.model_copy(update={"session_id": f"{first}-{attempt}"})
    if cut_off:
        go_on = ResumeRequest(
            session_id=cut_off, tool_capability_ceiling=request.tool_capability_ceiling,
            messages=[Message.text("user", f"You were stopped before you had answered. Go on, and give the whole answer. {EXPLAIN}")],
        )  # fmt: skip
        try:
            return RunOutcome.from_events([event async for event in app.resume(go_on)], session_id=cut_off)
        except SessionExecutionInProgress:
            raise
        except Exception as error:
            # The agent has changed since, for example, and Cayu won't go on with another one.
            logger.warning("A cut off explanation is started again: %s", type(error).__name__)
    return await run_once(app, request)


def _was_never_asked(outcome: ToolCallProposalOutcome) -> bool:
    """Whether Cayu stopped before it asked anyone, as it does once the budget is spent."""

    return outcome.status is ToolCallProposalStatus.UNSETTLED and outcome.approval_id is None


def _question(saving_id: str) -> str:
    return f"saving-{saving_key(saving_id)}"


async def _latest_question(app: CayuApp, saving_id: str) -> tuple[str, ToolCallProposalOutcome | None]:
    """The session that asks about a saving, and how it stands: None when it is still to be asked."""

    session_id = first = _question(saving_id)
    attempt = 1
    while (outcome := await app.read_tool_call_proposal(session_id)) and (
        outcome.status not in ANSWERED_OR_WAITING
        # Approved, but the session ended before it was sent and will never go on.
        or (outcome.status is ToolCallProposalStatus.UNSETTLED and outcome.abandoned)
        or _was_never_asked(outcome)
    ):
        attempt += 1
        session_id = f"{first}-{attempt}"
    return session_id, outcome


async def _withdraw_all_but(app: CayuApp, suggested: set[str]) -> None:
    """Take back every waiting question that this check didn't come to by itself: its resource must be left
    alone by now, is gone or in another account, or AWS advises another size. If the reason passes, such as
    a read that failed, a later check asks again."""

    kept = {_question(saving_id) for saving_id in suggested}
    query = SessionQuery(provider_name="cayu-tool-proposal", status=SessionStatus.INTERRUPTED)
    waiting = []
    while True:
        page = await app.session_store.list_sessions(query)
        waiting += [session.id for session in page.sessions]
        if page.next_cursor is None:
            break
        query = query.model_copy(update={"cursor": page.next_cursor})
    for session_id in waiting:
        # A question asked a second time is `saving-KEY-2`.
        if not session_id.startswith("saving-") or "-".join(session_id.split("-")[:2]) in kept:
            continue
        outcome = await app.read_tool_call_proposal(session_id)
        if outcome is not None and outcome.status is ToolCallProposalStatus.PENDING_APPROVAL:
            try:
                await app.close_session(session_id, reason="The latest check no longer suggests this.", waiting_on=outcome.approval_id)
            except SessionStatusConflict:
                # Answered at this moment. If that was a yes, the tool looks at the rules itself.
                pass


async def _propose(app: CayuApp, where: str, saving: dict[str, Any], account: str) -> dict[str, Any]:
    """Ask a person about a saving until they answer: its session is named after the saving, so
    tomorrow's check finds today's question, or the answer to it. An approval that couldn't be
    sent is no answer, so it is asked again; the tool itself makes sure that nothing is sent twice."""

    session_id, outcome = await _latest_question(app, saving["id"])
    if outcome is not None and outcome.approval_refusal:
        # Asked by an earlier version of this agent, so approving it would be refused. Ask afresh.
        await app.close_session(session_id, reason="Asked again by a newer version of the agent.")
        return await _propose(app, where, saving, account)
    if outcome is None:
        arguments = approved_saving.arguments(where, saving, account)
        outcome = await app.propose_tool_call(
            AGENT.name, approved_saving.TOOL.spec.name, arguments, session_id=session_id, title=f"{saving['title']} ({saving['estimate']})"
        )
    status = {"status": "not_asked"} if _was_never_asked(outcome) else {}
    return {"session_id": session_id, **standing(outcome), **status}
