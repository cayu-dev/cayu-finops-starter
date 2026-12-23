# Leave out changes you expect

Use this when a normal swing keeps being reported: the bill follows orders or uploads, or a job runs on the first of the month.
`guidance.md` can make the words calmer, but the change is still on the page and still posted. Whether it is news has to be decided in code.

## Ask first

- What drives the swing? A date is easy. A number, such as orders a day, has to be read from somewhere.
- Where can a program read that number, with a key that can only read, and does it have the last four weeks?
- How much is too much even then? Twice the orders may explain twice the cost, not ten times.

## Steps

1. New file `domain/expected.py`. This example has a date and a number. Keep the one they need.

   ```python
   """Changes that are no news, and why. PUT YOUR OWN HERE."""

   from __future__ import annotations

   from datetime import timedelta
   from decimal import Decimal

   from domain.account import Account
   from domain.changes import HISTORY_DAYS, Change

   STORAGE = "Amazon Simple Storage Service"
   # Services whose cost follows the number of orders.
   FOLLOWS_ORDERS = {"Amazon Elastic Compute Cloud - Compute"}


   def why_expected(change: Change, account: Account) -> str | None:
       if change.service == STORAGE and change.day.day == 1 and change.monthly > 0:
           return "Photos are copied to the archive on the first of each month."
       if change.service in FOLLOWS_ORDERS and _follows_orders(change, account):
           return "It moved with the number of orders."
       return None


   def _follows_orders(change: Change, account: Account) -> bool:
       """Whether one order cost no more than on the days before, or for a drop, no less."""

       days = [change.day - timedelta(days=back) for back in range(HISTORY_DAYS + 1)]
       # Without every day's number nothing is explained by it, so the change is reported.
       if not all(account.orders.get(day) for day in days):
           return False
       now, *before = (_cost(account, change.service, day) / account.orders[day] for day in days)
       return now <= max(before) if change.monthly > 0 else now >= min(before)


   def _cost(account: Account, service: str, day: object) -> Decimal:
       return sum((c.amount for c in account.costs if c.service == service and c.day == day), Decimal(0))
   ```

2. For a number, add `orders: Mapping[date, int]` to `Account` in `domain/account.py`, and to `parse_account`:
   `orders={date.fromisoformat(day): int(count) for day, count in data.get("orders", {}).items()},`.
   Read it in `handle_daily` (`operations/tasks.py`), after `read_account`, into `data["orders"]`. If that fails, add a line to `data["gaps"]` and go
   on. Then nothing is explained by orders, and the change is reported.
3. In `build_report` (`domain/report.py`), split what was found. `changes` then holds only news, so the model, the
   month's figures, Slack and mail all leave the rest out with no change of their own.

   ```python
       found = [(change, why_expected(change, account)) for change in find_changes(account)]
       changes = [change for change, why in found if why is None]
   ```

   Beside `"changes"`, add
   `"expected": [{"title": SERVICES.get(c.service, c.service), "cost": money(c.cost), "why": why} for c, why in found if why],`.
4. On the page, show `expected` with its reasons, as `left_out` is shown. A rule must never look like "nothing happened".
5. Take the same expectation out of `guidance.md`. The model isn't told about these changes any more.

## Test without an account

In `tests/test_costs.py`, for each rule: the change it explains is in `expected`, and the same change is news when it
is larger than the reason allows. For a number, also that a missing day makes it news.

## Check with the real one

Reading the number needs the person's yes. Show them what the rule would have left out in the last month before you rely on it.
