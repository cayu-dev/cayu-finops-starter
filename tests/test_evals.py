"""The evals refuse what the page can't show."""

import pytest

from evals.agent import REPLIES
from evals.agent_scorer import MARKDOWN

PLAIN = REPLIES["names-cost-and-cause"]


@pytest.mark.parametrize(
    "answer",
    [
        f"### Cost changes\n\n{PLAIN}",
        f"{PLAIN}\n\n## Next",
        f"1. {PLAIN}",
        f"{PLAIN}\n  - Ask the platform team.",
        f"* {PLAIN}",
        f"{PLAIN}\n| Charge | Amount |\n|---|---|",
        f"**Network costs** rose. {PLAIN}",
        f"*Network costs* rose. {PLAIN}",
        f"`nat-sample1` is new. {PLAIN}",
        f"See [the bill](https://example.com). {PLAIN}",
        f"> {PLAIN}",
        f"Cause | Increase\n--- | ---\n{PLAIN} | $580.74",
        f"Cost changes\n===\n{PLAIN}",
        f"{PLAIN}\n\n---\n\nAsk the platform team.",
        f"~~~\n{PLAIN}\n~~~",
        f"_Network costs_ rose. {PLAIN}",
        f"***Network costs*** rose. {PLAIN}",
        f"See [the bill][1]. {PLAIN}",
        f"{PLAIN}[^1]",
        f"<b>Network costs</b> rose. {PLAIN}",
        f"Costs rose by \\$580.74. {PLAIN}",
    ],
)
def test_markdown_is_refused_wherever_it_stands(answer):
    assert MARKDOWN.search(answer)


@pytest.mark.parametrize(
    "answer",
    [
        *REPLIES.values(),
        "Costs rose by $580.74 - from $599.31 to $1,180.05.\n\nIssue #3 has more, and my_app__logs is new.",
        "Costs fell to\n2.5 dollars, 3 * 4 hours of use (one server).",
        "2*3*4 hours, under <5% of the bill, in _staging and prod_eu. [Up to March 12]",
        "The user\u2019s bucket velomarrow-photos -- and its copy -- cost $4.20; ~10% more (+$0.40).",
    ],
)
def test_plain_text_is_not(answer):
    assert not MARKDOWN.search(answer)
