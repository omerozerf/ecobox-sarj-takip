"""A poll in which (nearly) every recorded socket reads offline is an API outage, not data.

Four times in the first month all 168 Ecobox sockets went offline in the same poll and came
back together a few minutes later; the largest real simultaneous offline spell was 12
sockets. Read as samples, such a poll ends every stay at once and, when it clears, fires
"socket freed" notifications for sockets that never changed. The recorder and the snapshot
importer therefore skip it, so the existing gap rule (`ecobox.sequence`) treats the moment as
unobserved.

A small record scope (one site of a dozen sockets) can genuinely lose power as a whole, so the
rule needs at least OUTAGE_MIN_CONNECTORS samples before it calls anything an outage.
"""

from collections.abc import Sequence

from ecobox.state import OFFLINE

OUTAGE_SHARE = 0.8
OUTAGE_MIN_CONNECTORS = 40


class OutageError(RuntimeError):
    """The status endpoint answered, but with an outage: the poll observed nothing."""


def is_outage(states: Sequence[str]) -> bool:
    if len(states) < OUTAGE_MIN_CONNECTORS:
        return False
    return sum(state == OFFLINE for state in states) / len(states) >= OUTAGE_SHARE


def describe(states: Sequence[str]) -> str:
    return f"outage: {sum(s == OFFLINE for s in states)}/{len(states)} offline"
