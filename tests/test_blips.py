import unittest
from datetime import UTC, datetime, timedelta

import helpers  # noqa: F401  (path setup + network guard)

from ecobox.blips import absorb_blips
from ecobox.records import Transition

T0 = datetime(2026, 11, 10, 6, 0, tzinfo=UTC)
TWELVE = timedelta(minutes=12)


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def tr(minutes, prev, new, uncertain=False, cid="a"):
    return Transition(cid, at(minutes), prev, new, None if prev is None else at(minutes - 3),
                      uncertain)


def pairs(transitions):
    return [(t.connector_id, t.prev_state, t.new_state) for t in transitions]


class AbsorbBlipsTest(unittest.TestCase):
    def test_short_offline_inside_charging_is_absorbed(self):
        out = absorb_blips([tr(0, "available", "charging"), tr(60, "charging", "offline"),
                            tr(66, "offline", "charging"), tr(180, "charging", "available")],
                           TWELVE)
        self.assertEqual(pairs(out), [("a", "available", "charging"),
                                      ("a", "charging", "available")])

    def test_blip_exactly_at_the_limit_is_absorbed(self):
        out = absorb_blips([tr(60, "charging", "offline"), tr(72, "offline", "charging")],
                           TWELVE)
        self.assertEqual(out, [])

    def test_long_offline_is_kept(self):
        items = [tr(0, "available", "charging"), tr(60, "charging", "offline"),
                 tr(73, "offline", "charging"), tr(180, "charging", "available")]
        self.assertEqual(absorb_blips(items, TWELVE), items)

    def test_uncertain_return_is_not_absorbed(self):
        items = [tr(0, "available", "charging"), tr(60, "charging", "offline"),
                 tr(66, "offline", "charging", uncertain=True)]
        self.assertEqual(absorb_blips(items, TWELVE), items)

    def test_uncertain_drop_is_not_absorbed(self):
        items = [tr(60, "charging", "offline", uncertain=True), tr(66, "offline", "charging")]
        self.assertEqual(absorb_blips(items, TWELVE), items)

    def test_blip_into_other_state_is_kept(self):
        items = [tr(0, "available", "charging"), tr(60, "charging", "offline"),
                 tr(66, "offline", "available")]
        self.assertEqual(absorb_blips(items, TWELVE), items)

    def test_short_faulted_between_available_is_absorbed(self):
        out = absorb_blips([tr(10, "available", "faulted"), tr(13, "faulted", "available")],
                           TWELVE)
        self.assertEqual(out, [])

    def test_short_maintenance_is_kept(self):
        items = [tr(10, "available", "maintenance"), tr(13, "maintenance", "available")]
        self.assertEqual(absorb_blips(items, TWELVE), items)

    def test_other_connectors_are_independent(self):
        out = absorb_blips([tr(0, "available", "charging", cid="a"),
                            tr(60, "charging", "offline", cid="a"),
                            tr(62, "available", "charging", cid="b"),
                            tr(66, "offline", "charging", cid="a"),
                            tr(70, "charging", "available", cid="b")], TWELVE)
        self.assertEqual(pairs(out), [("a", "available", "charging"),
                                      ("b", "available", "charging"),
                                      ("b", "charging", "available")])

    def test_first_observation_is_never_paired(self):
        items = [tr(0, None, "offline"), tr(3, "offline", "available")]
        self.assertEqual(absorb_blips(items, TWELVE), items)


if __name__ == "__main__":
    unittest.main()
