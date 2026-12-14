import unittest

import helpers  # noqa: F401  (path setup + network guard)

from ecobox.outage import OUTAGE_MIN_CONNECTORS, is_outage


class IsOutageTest(unittest.TestCase):
    def test_all_offline_large_scope_is_outage(self):
        self.assertTrue(is_outage(["offline"] * 165 + ["available"] * 3))

    def test_eighty_percent_offline_is_outage(self):
        self.assertTrue(is_outage(["offline"] * 40 + ["charging"] * 10))

    def test_partial_offline_is_not_outage(self):
        self.assertFalse(is_outage(["offline"] * 12 + ["available"] * 156))

    def test_faulted_does_not_count_as_offline(self):
        self.assertFalse(is_outage(["faulted"] * 168))

    def test_small_scope_never_counts_as_outage(self):
        self.assertFalse(is_outage(["offline"] * 13))
        self.assertFalse(is_outage(["offline"] * (OUTAGE_MIN_CONNECTORS - 1)))

    def test_empty_poll_is_not_outage(self):
        self.assertFalse(is_outage([]))


if __name__ == "__main__":
    unittest.main()
