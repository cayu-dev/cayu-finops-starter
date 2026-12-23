"""What must never be suggested, whatever AWS recommends. PUT YOUR OWN HERE.

This is code because it must always hold. `find_savings` leaves these out, the daily check takes back
questions already asked about them, and `tools/approved_saving.py` asks again just before it sends. The page
says what was left out and why. The model is told too, for its answers in conversations, but there it is an
instruction and not a guarantee."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.account import Resource
    from domain.savings import Saving

# The exact name, id or ARN of a resource, and why. A name counts in every region. A whole kind of saving can
# be named too, by its word in `domain/savings.py`: "leftover", "idle", "oversized" or "commitment" (Savings
# Plans). The page and the model get the reason as you write it.
NEVER_SUGGEST = {
    "i-sample-standby": "It takes over when the main database fails, so it is idle on purpose.",
}
# A tag and its value, and why. Upper and lower case count as the same.
NEVER_TAGGED = {
    ("keep", "yes"): "Its team tagged it to be kept.",
}
# Stopping or deleting one of these can take others with it that have tags of their own. The check doesn't read
# those, so it can't tell whether one is to be kept. Read them and list them in the saving's `resources` before you take a line out.
TAKES_OTHERS = {
    "AutoScalingGroup": "Which servers are in this group isn't read, so one of them may have to be left alone.",
    "ElastiCacheCluster": "The tags of its nodes and backups aren't read, so one of them may have to be left alone.",
    "MemoryDBCluster": "The tags of its snapshots aren't read, so one of them may have to be left alone.",
    "DocumentDBCluster": "The tags of its instances and backups aren't read, so one of them may have to be left alone.",
    "SageMakerEndpoint": "The tags of the inference components on it aren't read, so one of them may have to be left alone.",
    "WorkSpaces": "It may have a standby in another region, and the tags of that one aren't read.",
}


def _names(resource: Resource) -> tuple[str, ...]:
    """What a rule may call it. AWS writes some ARNs, a snapshot's for one, without the account number."""

    parts = resource.arn.split(":", 5)
    without = ":".join([*parts[:4], "", *parts[5:]])
    return resource.name, resource.arn, without


def why_never(saving: Saving) -> str | None:
    """Why this may not be suggested, or None when it may. One resource that must be left alone is enough.
    For a rule that names and tags can't express, add a condition here."""

    if why := NEVER_SUGGEST.get(saving.kind):
        return why
    for resource in saving.resources:
        if why := next((NEVER_SUGGEST[name] for name in _names(resource) if name in NEVER_SUGGEST), None):
            return why
        if why := TAKES_OTHERS.get(resource.what):
            return why
        if NEVER_TAGGED and resource.tags is None:
            return "Its tags couldn't be read, so it may be one that must be left alone."
        tags = {(name.lower(), value.lower()) for name, value in (resource.tags or {}).items()}
        for (name, value), why in NEVER_TAGGED.items():
            if (name.lower(), value.lower()) in tags:
                return why
    return None


def in_words() -> list[str]:
    """The two lists, for the model."""

    tagged = {f"anything tagged {name}={value}": why for (name, value), why in NEVER_TAGGED.items()}
    return [f"Never suggest stopping, changing, deleting or buying {what}. {why}" for what, why in (NEVER_SUGGEST | tagged).items()]
