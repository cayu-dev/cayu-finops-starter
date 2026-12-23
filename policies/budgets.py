"""The monthly budget for the agent's own model calls, checked before each one."""

from cayu.budgets import (
    BudgetLimit,
    BudgetPolicy,
    BudgetWindow,
    ModelPrice,
    default_price_book,
)

from configuration.finops import monthly_budget


def build_budget_policy(agent_name: str) -> BudgetPolicy | None:
    amount = monthly_budget()
    if amount is None:
        return None
    month = BudgetWindow.calendar(period="month")
    # Asking a person about a saving calls no model. Without a price of zero for that step, Cayu can't
    # check it against the budget and refuses it, so nobody would be asked anything.
    asking = ModelPrice.fixed(
        provider_name="cayu-tool-dispatch", model="tool-proposal", input_per_million=0, output_per_million=0, match="exact"
    )
    prices = default_price_book().with_prices(asking)
    return BudgetPolicy(limits=(BudgetLimit.usd(amount, scope="agent", key=agent_name, window=month, pricing=prices),))
