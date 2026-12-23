"""`guidance.md` reaches the model, can't be missing, and never outranks the rules in code."""

import asyncio
import subprocess
from pathlib import Path

import pytest
from cayu.sessions import InMemorySessionStore

from domain.never_suggest import in_words
from operations.daily import run_daily
from prompts import agent as prompts
from sample.account import sample_account
from tests.conftest import an_app, closing

ROOT = Path(__file__).parents[1]


def _told(app, provider):
    asyncio.run(closing(app, run_daily(app, sample_account())))
    return "\n".join(part.text for m in provider.requests[0].messages if m.role == "system" for part in m.content)


def test_the_model_is_given_the_guidance_and_then_the_rules(monkeypatch, tmp_path):
    mine = tmp_path / "guidance.md"
    mine.write_text("Costs of the zebra project are always expected.")
    monkeypatch.setattr(prompts, "GUIDANCE", mine)
    told = _told(*an_app())
    assert "zebra project" in told
    # Last, so nothing in the file can loosen them.
    assert told.index("</guidance>") < told.index("These rules always hold")
    assert in_words() and all(rule in told for rule in in_words())


def test_changed_guidance_explains_the_same_day_again(monkeypatch, tmp_path):
    mine = tmp_path / "guidance.md"
    monkeypatch.setattr(prompts, "GUIDANCE", mine)
    sessions, asked = InMemorySessionStore(), []
    for text in ("Be brief.", "Be brief.", "Be thorough."):
        mine.write_text(text)
        app, provider = an_app(session_store=sessions)
        asyncio.run(closing(app, run_daily(app, sample_account())))
        asked.append(len(provider.requests))
    assert asked == [1, 0, 1]


def test_the_file_in_the_project_is_the_one_used():
    assert prompts.GUIDANCE == ROOT / "guidance.md"
    assert prompts.GUIDANCE.read_text().strip() in _told(*an_app())


@pytest.mark.parametrize("text", [None, "", "  \n"])
def test_without_guidance_the_agent_does_not_start(monkeypatch, tmp_path, text):
    mine = tmp_path / "guidance.md"
    if text is not None:
        mine.write_text(text)
    monkeypatch.setattr(prompts, "GUIDANCE", mine)
    with pytest.raises(RuntimeError, match="guidance.md is missing or empty"):
        an_app()


def test_the_guidance_is_deployed():
    """`cayu cloud deploy` sends what Git doesn't ignore."""

    listed = ["git", "-C", str(ROOT), "ls-files", "--cached", "--others", "--exclude-standard", "guidance.md"]
    found = subprocess.run(listed, capture_output=True, text=True)
    if found.returncode:
        pytest.skip("not a Git repository")
    assert found.stdout.strip() == "guidance.md"
