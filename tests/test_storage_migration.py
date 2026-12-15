import sqlite3
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (path setup + network guard)

from ecobox.storage import SCHEMA, Storage, rebuild_samples_without_rowid

OLD_SAMPLES = """
DROP TABLE samples;
CREATE TABLE samples (
    poll_id              INTEGER NOT NULL REFERENCES poll_log(id),
    connector_id         TEXT    NOT NULL REFERENCES connectors(id),
    ts_utc               TEXT    NOT NULL,
    state                TEXT    NOT NULL,
    availability         INTEGER,
    charging_state       INTEGER,
    charging_state_name  TEXT,
    is_under_maintenance INTEGER,
    PRIMARY KEY (connector_id, ts_utc)
);
CREATE INDEX samples_poll ON samples(poll_id);
CREATE INDEX samples_ts ON samples(ts_utc);
"""


def table_sql(conn: sqlite3.Connection, name: str) -> str:
    return conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                        (name,)).fetchone()[0]


def index_names(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='samples'")}


class SamplesRebuildTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "old.sqlite3"

    def old_database(self) -> None:
        """A database as the recorder wrote it before samples became WITHOUT ROWID (and before
        extra_json was added), with three samples."""
        conn = sqlite3.connect(self.path)
        conn.executescript(SCHEMA)
        conn.executescript(OLD_SAMPLES)
        conn.executemany("INSERT INTO poll_log(id, ts_utc, kind, ok) VALUES (?, ?, 'status', 1)",
                         [(1, "2026-11-13T10:00:00Z"), (2, "2026-11-13T10:03:00Z")])
        conn.executemany(
            "INSERT INTO connectors(id, charge_point_id, connector_order, type, power_kw, "
            "has_barrier, first_seen_utc, last_seen_utc) VALUES (?, 'cp', 1, 1, 22, 0, '', '')",
            [("a",), ("b",)])
        conn.executemany(
            "INSERT INTO samples(poll_id, connector_id, ts_utc, state, availability, "
            "charging_state, charging_state_name, is_under_maintenance) VALUES (?,?,?,?,?,?,?,?)",
            [(1, "a", "2026-11-13T10:00:00Z", "available", 1, 3, "Available", 0),
             (1, "b", "2026-11-13T10:00:00Z", "charging", 2, 2, "Charging", 0),
             (2, "a", "2026-11-13T10:03:00Z", "offline", 5, None, None, None)])
        conn.commit()
        conn.close()

    def test_migration_rebuilds_once_and_keeps_rows(self):
        self.old_database()
        storage = Storage(self.path)
        self.addCleanup(storage.close)
        conn = storage._conn
        rows = conn.execute("SELECT poll_id, connector_id, ts_utc, state, availability, "
                            "charging_state, charging_state_name, is_under_maintenance, "
                            "extra_json FROM samples ORDER BY connector_id, ts_utc").fetchall()
        self.assertEqual(rows, [
            (1, "a", "2026-11-13T10:00:00Z", "available", 1, 3, "Available", 0, None),
            (2, "a", "2026-11-13T10:03:00Z", "offline", 5, None, None, None, None),
            (1, "b", "2026-11-13T10:00:00Z", "charging", 2, 2, "Charging", 0, None)])
        self.assertIn("WITHOUT ROWID", table_sql(conn, "samples"))
        self.assertEqual(index_names(conn), set())
        self.assertFalse(rebuild_samples_without_rowid(conn))  # a second open changes nothing

    def test_rebuild_leaves_no_wal_behind(self):
        self.old_database()
        storage = Storage(self.path)
        self.addCleanup(storage.close)
        wal = Path(str(self.path) + "-wal")
        self.assertEqual(wal.stat().st_size if wal.exists() else 0, 0)

    def test_failed_rebuild_leaves_the_old_table_and_can_be_retried(self):
        self.old_database()
        conn = sqlite3.connect(self.path)
        conn.execute("INSERT INTO samples(poll_id, connector_id, ts_utc, state) "
                     "VALUES (9, 'a', '2026-11-13T10:06:00Z', 'available')")  # no poll 9
        conn.commit()
        conn.close()
        with self.assertRaises(sqlite3.IntegrityError):
            Storage(self.path)
        conn = sqlite3.connect(self.path)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertNotIn("samples_rebuilt", tables)
        self.assertNotIn("WITHOUT ROWID", table_sql(conn, "samples"))
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0], 4)
        conn.execute("DELETE FROM samples WHERE poll_id = 9")
        conn.commit()
        conn.close()
        storage = Storage(self.path)  # fixed data: the next open migrates
        self.addCleanup(storage.close)
        self.assertIn("WITHOUT ROWID", table_sql(storage._conn, "samples"))

    def test_leftover_rebuild_table_does_not_block_opening(self):
        self.old_database()
        conn = sqlite3.connect(self.path)
        conn.execute("CREATE TABLE samples_rebuilt (x)")
        conn.commit()
        conn.close()
        storage = Storage(self.path)
        self.addCleanup(storage.close)
        self.assertEqual(storage._conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0], 3)

    def test_new_database_starts_without_rowid(self):
        storage = Storage(self.path)
        self.addCleanup(storage.close)
        self.assertIn("WITHOUT ROWID", table_sql(storage._conn, "samples"))
        self.assertEqual(index_names(storage._conn), set())
        self.assertFalse(rebuild_samples_without_rowid(storage._conn))

    def test_duplicate_sample_is_still_refused(self):
        storage = Storage(self.path)
        self.addCleanup(storage.close)
        conn = storage._conn
        conn.execute("PRAGMA foreign_keys = OFF")
        insert = ("INSERT INTO samples(poll_id, connector_id, ts_utc, state) "
                  "VALUES (1, 'a', '2026-11-13T10:00:00Z', 'available')")
        conn.execute(insert)
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(insert)


if __name__ == "__main__":
    unittest.main()
