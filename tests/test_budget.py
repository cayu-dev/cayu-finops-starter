"""The monthly budget stops the model, never the figures or the questions."""

import asyncio

import pytest
from cayu.evals import ScriptedModelProvider
from cayu.providers import ModelStreamEvent
from cayu.sessions import InMemorySessionStore
from cayu.tasks import InMemoryTaskStore

from operations.daily import run_daily
from tests.conftest import an_account, an_app, closing


@pytest.mark.parametrize("name, model", [("openai", "gpt-6-astra"), ("anthropic", "claude-opus-5-5")])
def test_with_a_real_model_and_a_budget_people_are_still_asked(github, monkeypatch, name, model):
    monkeypatch.setenv("CAYU_MODEL", model)
    monkeypatch.setenv("FINOPS_MONTHLY_BUDGET_USD", "100")
    usage = {"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100}
    reply = [ModelStreamEvent.text_delta("Ok."), ModelStreamEvent.completed({"finish_reason": "stop", "usage": usage})]
    app, _ = an_app(provider=ScriptedModelProvider([reply], name=name))

    report = asyncio.run(closing(app, run_daily(app, an_account())))
    assert report["explanation"] == {"text": "Ok.", "problem": None}
    assert {s["proposal"]["status"] for s in report["savings"]} == {"pending_approval"}


def test_a_spent_budget_stops_the_model_and_asks_about_savings_later(github, monkeypatch):
    monkeypatch.setenv("CAYU_MODEL", "gpt-6-astra")
    usage = {"input_tokens": 9_000_000, "output_tokens": 0, "total_tokens": 9_000_000}
    reply = [ModelStreamEvent.text_delta("Spent."), ModelStreamEvent.completed({"finish_reason": "stop", "usage": usage})]
    stores = {"session_store": InMemorySessionStore(), "task_store": InMemoryTaskStore()}

    async def check(budget):
        monkeypatch.setenv("FINOPS_MONTHLY_BUDGET_USD", budget)
        provider = ScriptedModelProvider([reply], name="openai")
        app, _ = an_app(**stores, provider=provider)
        async with app:
            return await run_daily(app, an_account()), len(provider.requests)

    spent, _ = asyncio.run(check("1"))
    assert "Budget reached" in spent["explanation"]["problem"]
    assert {s["proposal"]["status"] for s in spent["savings"]} == {"not_asked"}
    still, calls = asyncio.run(check("1"))
    assert "Budget reached" in still["explanation"]["problem"] and calls == 0
    raised, _ = asyncio.run(check("1000"))
    assert raised["explanation"] == {"text": "Spent.", "problem": None}
    assert {s["proposal"]["status"] for s in raised["savings"]} == {"pending_approval"}


def test_with_a_budget_a_model_without_a_price_is_never_called(github, monkeypatch):
    monkeypatch.setenv("CAYU_MODEL", "a-model-nobody-priced")
    monkeypatch.setenv("FINOPS_MONTHLY_BUDGET_USD", "100")
    provider = ScriptedModelProvider([], name="openai")
    app, _ = an_app(provider=provider)
    report = asyncio.run(closing(app, run_daily(app, an_account())))
    assert report["explanation"]["text"] is None and report["explanation"]["problem"] and not provider.requests


@pytest.mark.parametrize("amount", ["0", "-5", "lots", "NaN"])
def test_a_budget_that_is_not_an_amount_is_refused(monkeypatch, amount):
    monkeypatch.setenv("FINOPS_MONTHLY_BUDGET_USD", amount)
    with pytest.raises(ValueError, match="FINOPS_MONTHLY_BUDGET_USD"):
        an_app()
