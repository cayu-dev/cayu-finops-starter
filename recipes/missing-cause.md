# Name a cause it misses

Use this when a cost changed, someone knows why, and the page says that nothing was found. AWS records far too many events to
read them all, so the agent asks only for the names in a list.

1. Find the event in the AWS console under CloudTrail, Event history: its name, its source (such as `ecs.amazonaws.com`) and its region.
2. Add its name to `CAUSES` in `aws/collect.py`, under the service whose bill it moves, written as the bill writes it. For a new service,
   add the source, without `.amazonaws.com`, to `SOURCES`.
3. Each name costs at least half a second in each region (`EVENTS_PACE_SECONDS`), so add what starts, stops or resizes something billed,
   not everything. What there was no time for is listed as missing.
4. If its words read badly on the page, look at `_words` and `ACRONYMS` in `domain/report.py`.

CloudTrail doesn't record everything here: a busy day in the shop makes no event. Then write what is expected in `guidance.md`, or let the
agent look at usage with a script.

**Test:** `tests/test_aws_read.py` has a fake CloudTrail. Test that the event is asked for only when its service is on the bill.

**With the real one:** reading AWS needs the person's yes. Run a check within a day or two of the change: only the last complete day and the day before are read.
