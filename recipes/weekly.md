# Report once a week

Use this when nobody wants to hear about costs every day. A weekly report has to compare weeks. A daily check that runs
only on Mondays judges one day, and misses a jump that began on Tuesday and ended on Thursday.

## Ask first

- Which seven days are their week, and when do they want to read about it? Costs are complete two days late
  (`SETTLED_AFTER_DAYS` in `aws/collect.py`), so Monday to Sunday can be judged from Tuesday.
- Do they want to hear in a week when nothing changed? With `recipes/email.md` or `recipes/slack.md` that is a choice.

## Steps

1. In `domain/changes.py`, set `PERIOD_DAYS = 7` and `HISTORY_DAYS = 28`. A week is then compared with the four before it.
   A month's end is seen once in four weeks, so it still counts as unusual: `recipes/expected-changes.md`.
2. In `aws/collect.py`, set `DAYS = 35`, the 28 and the 7 together. In `changes`, read the events of the whole week and the day before it:
   `start` is `settled - timedelta(days=7)`, and `EndTime` is `start + timedelta(days=8)`. That is more to read in a busy account. What there was
   no time for is in `gaps`.
3. In `configuration/finops.py`, set `SCHEDULE = "0 7 * * 2"`, Tuesdays. For a week that ends on another day, move it as many days.
   **Check now** on another day judges the seven days up to two days ago.
4. Take the forecast out. A change that began on Thursday is only partly in the week, so "if this lasts, a month costs" would be too low. In
   `domain/report.py`, let `_change` give `"difference": money(change.cost - change.usual)` in place of `monthly`, and `_month` only `usual`. `cost` and `usual`
   are now a week's. In `domain/changes.py`, `monthly` still orders the changes and is what `WORTH_MENTIONING` is compared with.
5. Follow it through: the schema, `headline`, `Summary` and `ChangeCard` in `web/src/agent/costs.tsx` (it also says "that day" and "the
   two weeks before"), "what it comes to in a month" in `guidance.md`, and the explanation in `sample/account.py`.
6. In `sample/account.py`, set `DAYS = 35`, and let `SETTLED` be the last day of a week.

The names `daily` and `finops-daily` can stay. They are only names, and the page looks for them.

## Test without an account

The tests keep to a day and two weeks, whatever `domain/changes.py` says: set your two values in `the_templates_choices` (`tests/conftest.py`) too.
`tests/test_costs.py` already tests that a week finds a jump in the middle of it. Three others in that file then
expect a day's figures and fail: steady growth, a service that stops, and what the changes come to. Give them a week's. Add one
more: a week in which every day is as usual reports nothing.

## Check with the real one

Reading AWS needs the person's yes. Compare one week's total with Cost Explorer, for the same days.
