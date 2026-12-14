"""A poll in which (nearly) every recorded socket reads offline is an API outage, not data.

Four times in the first month all 168 Ecobox sockets went offline in the same poll and came
back together a few minutes later; the largest real simultaneous offline spell was 12
sockets. The recorder stores such a poll like any other (the blip filter in `ecobox.blips`
keeps a short one from splitting stays) but does not announce its transitions, and announces
the next poll's changes against the states from before the outage, so no "socket freed"
message goes out for a socket that never changed.

A small record scope (one site of a dozen sockets) can genuinely lose power as a whole, so the
rule needs at least OUTAGE_MIN_CONNECTORS samples before it calls anything an outage.
"""

from collections.abc import Sequence

from ecobox.state import OFFLINE

OUTAGE_SHARE = 0.8
OUTAGE_MIN_CONNECTORS = 40


def is_outage(states: Sequence[str]) -> bool:
    if len(states) < OUTAGE_MIN_CONNECTORS:
        return False
    return sum(state == OFFLINE for state in states) / len(states) >= OUTAGE_SHARE


def describe(states: Sequence[str]) -> str:
    return f"outage: {sum(s == OFFLINE for s in states)}/{len(states)} offline"
