"""Short outages of one socket, removed from the transition stream before analysis.

The Ecobox API now and then reports a socket offline (or faulted) for one or two polls while a
car stays plugged in. Read literally, that blip ends a stay and starts a new one, and the
return to charging counts as a plug-in. Measured over the first month: 368 stays split this
way, most blips one poll (six minutes) long.

The recorded `transitions` table keeps every blip; only the analysis reads through this filter.
A blip is absorbed only when both of its edges were observed (no gap before either), because a
gap could hide a real unplug and a new plug-in.
"""

from collections.abc import Iterable
from datetime import timedelta

from ecobox.records import Transition
from ecobox.state import FAULTED, OFFLINE, UNAVAILABLE

BLIP_STATES = frozenset({OFFLINE, FAULTED, UNAVAILABLE})
DEFAULT_BLIP_MAX = timedelta(seconds=720)
"""Four polls; `Config.blip_max_s` overrides it for the analysis."""


def absorb_blips(transitions: Iterable[Transition], max_blip: timedelta) -> list[Transition]:
    """`transitions` without every X → blip → X pair at most `max_blip` long.

    Order is kept as given; pairs are found per connector in time order.
    """
    items = list(transitions)
    by_connector: dict[str, list[int]] = {}
    for index, t in enumerate(items):
        by_connector.setdefault(t.connector_id, []).append(index)
    dropped: set[int] = set()
    for indexes in by_connector.values():
        indexes.sort(key=lambda i: items[i].ts)
        k = 0
        while k + 1 < len(indexes):
            into, back = items[indexes[k]], items[indexes[k + 1]]
            if _is_blip(into, back, max_blip):
                dropped.update((indexes[k], indexes[k + 1]))
                k += 2
            else:
                k += 1
    return [t for index, t in enumerate(items) if index not in dropped]


def _is_blip(into: Transition, back: Transition, max_blip: timedelta) -> bool:
    return (into.prev_state is not None
            and into.new_state in BLIP_STATES
            and into.prev_state not in BLIP_STATES
            and back.prev_state == into.new_state
            and back.new_state == into.prev_state
            and not into.uncertain and not back.uncertain
            and back.ts - into.ts <= max_blip)
