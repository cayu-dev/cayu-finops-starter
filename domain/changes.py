"""Which services' daily cost moved, by how much, and what changed around then."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from domain.account import Account, Event
from domain.money import CENT, mean, per_month

# How many days are looked at together: 1 compares a day with the days before it, 7 a week with the
# weeks before it (`recipes/weekly.md`).
PERIOD_DAYS = 1
# What they are compared with, a multiple of `PERIOD_DAYS`. Two full weeks, so every weekday is
# compared with itself at least twice.
HISTORY_DAYS = 14
# The smallest change worth reporting, in dollars a month. 0: none was chosen, so every change that moves
# the bill is reported. It is measured from the edge of the usual range and not from the average, so
# storage that grows a little and is at its highest every day isn't news every day.
WORTH_MENTIONING = 0


@dataclass(frozen=True)
class Activity:
    """The same event, however often it happened: a hundred new disks are one line, not a hundred."""

    name: str
    count: int
    first: datetime
    resources: tuple[str, ...]


@dataclass(frozen=True)
class Change:
    service: str
    day: date
    cost: Decimal
    usual: Decimal
    # What the change comes to if it lasts a month. Negative when the cost fell.
    monthly: Decimal
    is_new: bool
    # The usage types behind it, largest first.
    usage: tuple[tuple[str, Decimal], ...]
    # What was changed in this service in that period and the day before it, rarest first: something
    # that happens all the time is seldom why now is different.
    activity: tuple[Activity, ...]


def daily_totals(account: Account) -> dict[date, Decimal]:
    totals: dict[date, Decimal] = defaultdict(Decimal)
    for cost in account.costs:
        totals[cost.day] += cost.amount
    return dict(sorted(totals.items()))


def _activity(events: list[Event]) -> tuple[Activity, ...]:
    named: dict[str, list[Event]] = defaultdict(list)
    for event in events:
        named[event.name].append(event)
    grouped = [
        Activity(name, len(same), min(e.at for e in same), tuple(sorted({r for e in same for r in e.resources})))
        for name, same in named.items()
    ]
    return tuple(sorted(grouped, key=lambda a: (a.count, a.first)))


def can_compare(account: Account, day: date | None = None) -> bool:
    """Whether there is enough history to say what is usual, and `day` itself has costs. A day without a single
    one hasn't arrived yet: every service would seem to have stopped."""

    day = day or account.settled
    first = day - timedelta(days=HISTORY_DAYS + PERIOD_DAYS - 1)
    days = {cost.day for cost in account.costs}
    return day in days and min(days) <= first and day <= account.settled


def usual_month(account: Account) -> Decimal:
    """What a month costs at the average of the `HISTORY_DAYS` before the last period."""

    totals = daily_totals(account)
    history = [account.settled - timedelta(days=n) for n in range(PERIOD_DAYS, HISTORY_DAYS + PERIOD_DAYS)]
    return per_month(mean(totals.get(day, Decimal(0)) for day in history))


def find_changes(account: Account, day: date | None = None) -> list[Change]:
    """The services whose cost in the period that ends on `day` (the last settled day) is outside the
    range of the periods in the `HISTORY_DAYS` before it, largest first. Too little history finds nothing: a new account
    has no usual cost to compare with. Nor does a day that hasn't settled, whose missing costs
    would look like savings."""

    day = day or account.settled
    if not can_compare(account, day):
        return []
    # Period 0 is the last one, period 1 the one before it.
    lines: dict[str, dict[str, dict[int, Decimal]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(Decimal)))
    for cost in account.costs:
        lines[cost.service][cost.usage][(day - cost.day).days // PERIOD_DAYS] += cost.amount
    earlier = range(1, HISTORY_DAYS // PERIOD_DAYS + 1)
    # An event late on one day costs a full day only on the next.
    recent = [e for e in account.events if day - timedelta(days=PERIOD_DAYS) <= e.at.date() <= day]

    changes = []
    for service, usage in lines.items():
        now = sum((periods[0] for periods in usage.values()), Decimal(0))
        before = [sum((periods[n] for periods in usage.values()), Decimal(0)) for n in earlier]
        outside = max(now - max(before), min(before) - now)
        # AWS bills in cents: a smaller move changes no bill.
        if outside < CENT or per_month(outside / PERIOD_DAYS) < WORTH_MENTIONING:
            continue
        usual = mean(before)
        parts = [(name, periods[0] - mean(periods[n] for n in earlier)) for name, periods in usage.items()]
        changes.append(
            Change(
                service=service, day=day, cost=now, usual=usual, monthly=per_month((now - usual) / PERIOD_DAYS),
                is_new=not any(before),
                usage=tuple(sorted((p for p in parts if p[1]), key=lambda p: -abs(p[1]))),
                activity=_activity([e for e in recent if e.service == service]),
            )
        )  # fmt: skip
    return sorted(changes, key=lambda change: -abs(change.monthly))
