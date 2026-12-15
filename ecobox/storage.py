"""SQLite storage. All timestamps are UTC ISO strings (see clock.to_db)."""

import json
import logging
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ecobox.blips import DEFAULT_BLIP_MAX, absorb_blips
from ecobox.clock import from_db, to_db
from ecobox.models import ChargePoint, ConnectorStatus, Tariff
from ecobox.records import (CatalogEntry, CurrentStatus, Gap, Sample, Subscription,
                            Transition)

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS poll_log (
    id            INTEGER PRIMARY KEY,
    ts_utc        TEXT    NOT NULL,
    kind          TEXT    NOT NULL,          -- 'status' | 'stations' | 'snapshot'
    ok            INTEGER NOT NULL,
    error         TEXT,
    rows_total    INTEGER,
    rows_in_scope INTEGER,
    duration_ms   INTEGER
);
CREATE INDEX IF NOT EXISTS poll_log_kind_ts ON poll_log(kind, ts_utc);

CREATE TABLE IF NOT EXISTS charge_points (
    id             TEXT PRIMARY KEY,
    display_name   TEXT NOT NULL,
    location_id    TEXT NOT NULL,
    location_name  TEXT NOT NULL,
    address        TEXT,
    latitude       REAL,
    longitude      REAL,
    is_public      INTEGER NOT NULL,
    first_seen_utc TEXT NOT NULL,
    last_seen_utc  TEXT NOT NULL,
    raw_json       TEXT NOT NULL,            -- latest list item, connectors included
    is_device_in_working_hours INTEGER,
    supports_auto_charge       INTEGER
);

CREATE TABLE IF NOT EXISTS connectors (
    id                 TEXT PRIMARY KEY,
    charge_point_id    TEXT NOT NULL REFERENCES charge_points(id),
    connector_order    INTEGER NOT NULL,
    type               INTEGER NOT NULL,     -- 1 = AC, 2 = DC
    power_kw           REAL NOT NULL,
    has_barrier        INTEGER NOT NULL,
    maintenance_title  TEXT,
    maintenance_end_at TEXT,
    first_seen_utc     TEXT NOT NULL,
    last_seen_utc      TEXT NOT NULL,
    socket_code        TEXT,
    reservation_status TEXT,                 -- latest connectorReservationStatus (JSON)
    nearby_reservations TEXT                 -- latest nearByConnectorReservations (JSON)
);

-- One row per connector per station-list refresh: the slowly changing fields worth a history
-- (reservations, maintenance, working hours). JSON columns are NULL when the API gave nothing.
CREATE TABLE IF NOT EXISTS catalog_snapshots (
    id                         INTEGER PRIMARY KEY,
    connector_id               TEXT NOT NULL REFERENCES connectors(id),
    ts_utc                     TEXT NOT NULL,
    reservation_status         TEXT,
    nearby_reservations        TEXT,
    is_under_maintenance       INTEGER,
    maintenance_title          TEXT,
    maintenance_end_at         TEXT,
    is_device_in_working_hours INTEGER,
    supports_auto_charge       INTEGER,
    is_public                  INTEGER,
    has_available_connectors   INTEGER
);
CREATE INDEX IF NOT EXISTS catalog_snapshots_conn ON catalog_snapshots(connector_id, ts_utc);

-- One row per distinct tariff seen on a connector; tariff_id NULL means the API gave none.
CREATE TABLE IF NOT EXISTS tariff_history (
    id             INTEGER PRIMARY KEY,
    connector_id   TEXT NOT NULL REFERENCES connectors(id),
    tariff_id      TEXT,
    energy_price   REAL,
    service_price  REAL,
    initial_price  REAL,
    currency       TEXT,
    vat            REAL,
    effective_date TEXT,
    first_seen_utc TEXT NOT NULL,
    last_seen_utc  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tariff_history_conn ON tariff_history(connector_id, id);

CREATE TABLE IF NOT EXISTS samples (
    poll_id              INTEGER NOT NULL REFERENCES poll_log(id),
    connector_id         TEXT    NOT NULL REFERENCES connectors(id),
    ts_utc               TEXT    NOT NULL,
    state                TEXT    NOT NULL,   -- normalised
    availability         INTEGER,            -- raw fields from the status endpoint
    charging_state       INTEGER,
    charging_state_name  TEXT,
    is_under_maintenance INTEGER,
    extra_json           TEXT,               -- unknown status fields, NULL while there are none
    PRIMARY KEY (connector_id, ts_utc)
) WITHOUT ROWID;                             -- every reader looks samples up by connector

CREATE TABLE IF NOT EXISTS transitions (
    id           INTEGER PRIMARY KEY,
    connector_id TEXT    NOT NULL REFERENCES connectors(id),
    ts_utc       TEXT    NOT NULL,           -- first sample showing new_state
    prev_state   TEXT,                       -- NULL: first observation of the connector
    new_state    TEXT    NOT NULL,
    prev_ts_utc  TEXT,                       -- last sample showing prev_state
    uncertain    INTEGER NOT NULL            -- 1: true change time unknown
);
CREATE INDEX IF NOT EXISTS transitions_conn_ts ON transitions(connector_id, ts_utc);

CREATE TABLE IF NOT EXISTS gaps (
    id           INTEGER PRIMARY KEY,
    connector_id TEXT NOT NULL REFERENCES connectors(id),
    from_ts_utc  TEXT NOT NULL,
    to_ts_utc    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS gaps_conn ON gaps(connector_id, from_ts_utc);

-- chat_id holds the transport's conversation id: an integer Telegram chat id, or a Slack
-- channel id stored as TEXT (SQLite keeps non-numeric text as text in an INTEGER column).
CREATE TABLE IF NOT EXISTS subscriptions (
    id            INTEGER PRIMARY KEY,
    chat_id       INTEGER NOT NULL,
    location_term TEXT,
    created_utc   TEXT NOT NULL,
    transport     TEXT NOT NULL DEFAULT 'telegram'
);

-- Small persistent key/value state of the front-ends (e.g. the Slack channel id and the
-- newest processed message ts), so a restart neither redoes a bootstrap nor replays messages.
CREATE TABLE IF NOT EXISTS service_state (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
"""

# Additive migrations for databases created by an older SCHEMA: (table, column, definition).
# Each runs only when the column is missing, so opening a database is idempotent.
ADDED_COLUMNS = (
    ("subscriptions", "transport", "TEXT NOT NULL DEFAULT 'telegram'"),
    ("charge_points", "is_device_in_working_hours", "INTEGER"),
    ("charge_points", "supports_auto_charge", "INTEGER"),
    ("connectors", "socket_code", "TEXT"),
    ("connectors", "reservation_status", "TEXT"),
    ("connectors", "nearby_reservations", "TEXT"),
    ("samples", "extra_json", "TEXT"),
)


def migrate(conn: sqlite3.Connection) -> bool:
    """Bring any earlier schema up to date, keeping every row. True when `samples` was rebuilt
    (the caller then reclaims the freed pages with VACUUM, outside any transaction)."""
    conn.executescript(SCHEMA)
    for table, column, definition in ADDED_COLUMNS:
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    return rebuild_samples_without_rowid(conn)


SAMPLE_COLUMNS = ("poll_id, connector_id, ts_utc, state, availability, charging_state, "
                  "charging_state_name, is_under_maintenance, extra_json")


def rebuild_samples_without_rowid(conn: sqlite3.Connection) -> bool:
    """Move a `samples` table created before it was WITHOUT ROWID into the current shape.

    The old table kept every row twice (rowid table plus the primary-key index) and carried two
    indexes no query used (`samples_poll`, `samples_ts`). False when the table already has the
    current shape.

    All or nothing: Python's sqlite3 commits DDL on its own unless a transaction is already
    open, so the rebuild opens one itself and the caller's `with conn` commits or rolls back
    every step together. A process killed half-way leaves the old table as it was.
    """
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='samples'"
                       ).fetchone()[0]
    if "WITHOUT ROWID" in sql.upper():
        return False
    create = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS samples ("):]
    create = create[:create.index(";") + 1]
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("DROP TABLE IF EXISTS samples_rebuilt")
    conn.execute(create.replace("IF NOT EXISTS samples (", "samples_rebuilt ("))
    conn.execute(f"INSERT INTO samples_rebuilt({SAMPLE_COLUMNS}) "
                 f"SELECT {SAMPLE_COLUMNS} FROM samples")
    conn.execute("DROP TABLE samples")  # its indexes go with it
    conn.execute("ALTER TABLE samples_rebuilt RENAME TO samples")
    return True


POLL_STATUS = "status"
"""A status poll made by this machine's recorder."""
POLL_SNAPSHOT = "snapshot"
"""A status snapshot taken by the remote collector and imported afterwards."""


@dataclass(frozen=True)
class SampleWrite:
    status: ConnectorStatus
    state: str


@dataclass(frozen=True)
class SampleWindow:
    """One connector's samples around a stretch whose derived rows must be replayed.

    `samples` runs from the first sample of the stretch through `end`, the first sample after
    it (None when the stretch reaches the newest sample). `anchor` is the sample just before.
    """
    connector_id: str
    anchor: tuple[datetime, str] | None
    samples: list[tuple[datetime, str]]
    end: datetime | None


def _optional_int(value: bool | None) -> int | None:
    return None if value is None else int(value)


def _in(ids: set[str]) -> str:
    """Placeholders for `connector_id IN (...)`."""
    return ",".join("?" * len(ids))


def _window(since: datetime | None, until: datetime | None,
            column: str = "ts_utc") -> tuple[str, list[str]]:
    """Extra SQL conditions and parameters for an optional [since, until) time window."""
    sql, params = "", []
    if since is not None:
        sql += f" AND {column} >= ?"
        params.append(to_db(since))
    if until is not None:
        sql += f" AND {column} < ?"
        params.append(to_db(until))
    return sql, params


class Storage:
    """Thread-safe facade over one SQLite connection."""

    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.execute("PRAGMA foreign_keys = ON")
        if str(path) != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        self._tx_depth = 0
        started = time.monotonic()
        with self._lock, self._conn:
            rebuilt = migrate(self._conn)
        if rebuilt:
            self._conn.execute("VACUUM")
            # In WAL mode VACUUM writes the whole database through the WAL, which keeps its
            # size until a truncating checkpoint: without one the saving never reaches the disk.
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            log.info("samples rebuilt WITHOUT ROWID and database vacuumed in %.1f s",
                     time.monotonic() - started)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Hold the storage lock and commit once at the end (rolled back on an exception).

        Re-entrant: a nested call joins the outer transaction. The `*_in_tx` writers below
        refuse to run outside one, so a batch is never committed half-way.
        """
        with self._lock:
            if self._tx_depth:
                self._tx_depth += 1
                try:
                    yield
                finally:
                    self._tx_depth -= 1
                return
            self._tx_depth = 1
            try:
                with self._conn:
                    yield
            finally:
                self._tx_depth = 0

    def _require_tx(self) -> None:
        if not self._tx_depth:
            raise RuntimeError("must run inside Storage.transaction()")

    # ----- poll log -------------------------------------------------------------------

    def log_failure(self, ts: datetime, kind: str, error: str, duration_ms: int) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO poll_log(ts_utc, kind, ok, error, duration_ms) VALUES (?,?,0,?,?)",
                (to_db(ts), kind, error, duration_ms))
            return cur.lastrowid

    def ok_status_poll_times(self) -> list[datetime]:
        """Successful polls of this machine's own recorder."""
        return self.ok_poll_times(POLL_STATUS)

    def ok_poll_times(self, *kinds: str) -> list[datetime]:
        """Successful observations of the given poll_log kinds (e.g. per source), oldest first."""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT ts_utc FROM poll_log WHERE kind IN ({','.join('?' * len(kinds))}) "
                f"AND ok=1 ORDER BY ts_utc", kinds).fetchall()
        return [from_db(r[0]) for r in rows]

    def poll_counts(self) -> tuple[int, int]:
        """(ok, failed) status polls."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(ok),0), COALESCE(SUM(1-ok),0) FROM poll_log "
                "WHERE kind='status'").fetchone()
        return int(row[0]), int(row[1])

    # ----- catalog --------------------------------------------------------------------

    def upsert_catalog(self, charge_points: list[ChargePoint], ts: datetime,
                       rows_total: int, duration_ms: int) -> None:
        now = to_db(ts)
        with self._lock, self._conn:
            for cp in charge_points:
                self._conn.execute(
                    """INSERT INTO charge_points(id, display_name, location_id, location_name,
                           address, latitude, longitude, is_public, first_seen_utc,
                           last_seen_utc, raw_json, is_device_in_working_hours,
                           supports_auto_charge)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(id) DO UPDATE SET display_name=excluded.display_name,
                           location_id=excluded.location_id, location_name=excluded.location_name,
                           address=excluded.address, latitude=excluded.latitude,
                           longitude=excluded.longitude, is_public=excluded.is_public,
                           last_seen_utc=excluded.last_seen_utc, raw_json=excluded.raw_json,
                           is_device_in_working_hours=excluded.is_device_in_working_hours,
                           supports_auto_charge=excluded.supports_auto_charge""",
                    (cp.id, cp.display_name, cp.location_id, cp.location_name, cp.address,
                     cp.latitude, cp.longitude, int(cp.is_public), now, now,
                     json.dumps(cp.raw, ensure_ascii=False),
                     _optional_int(cp.is_device_in_working_hours),
                     _optional_int(cp.supports_auto_charge)))
                for c in cp.connectors:
                    self._conn.execute(
                        """INSERT INTO connectors(id, charge_point_id, connector_order, type,
                               power_kw, has_barrier, maintenance_title, maintenance_end_at,
                               first_seen_utc, last_seen_utc, socket_code, reservation_status,
                               nearby_reservations)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                           ON CONFLICT(id) DO UPDATE SET charge_point_id=excluded.charge_point_id,
                               connector_order=excluded.connector_order, type=excluded.type,
                               power_kw=excluded.power_kw, has_barrier=excluded.has_barrier,
                               maintenance_title=excluded.maintenance_title,
                               maintenance_end_at=excluded.maintenance_end_at,
                               last_seen_utc=excluded.last_seen_utc,
                               socket_code=excluded.socket_code,
                               reservation_status=excluded.reservation_status,
                               nearby_reservations=excluded.nearby_reservations""",
                        (c.id, cp.id, c.connector_order, c.type, c.power_kw, int(c.has_barrier),
                         c.maintenance_title, c.maintenance_end_at, now, now, c.socket_code,
                         c.reservation_status, c.nearby_reservations))
                    self._record_tariff(c.id, c.tariff, now)
                    self._conn.execute(
                        "INSERT INTO catalog_snapshots(connector_id, ts_utc, reservation_status, "
                        "nearby_reservations, is_under_maintenance, maintenance_title, "
                        "maintenance_end_at, is_device_in_working_hours, supports_auto_charge, "
                        "is_public, has_available_connectors) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (c.id, now, c.reservation_status, c.nearby_reservations,
                         _optional_int(c.is_under_maintenance), c.maintenance_title,
                         c.maintenance_end_at, _optional_int(cp.is_device_in_working_hours),
                         _optional_int(cp.supports_auto_charge), int(cp.is_public),
                         _optional_int(cp.has_available_connectors)))
            self._conn.execute(
                "INSERT INTO poll_log(ts_utc, kind, ok, rows_total, rows_in_scope, duration_ms) "
                "VALUES (?, 'stations', 1, ?, ?, ?)",
                (now, rows_total, sum(len(cp.connectors) for cp in charge_points), duration_ms))

    def _record_tariff(self, connector_id: str, tariff: Tariff | None, now: str) -> None:
        key = (None,) * 6 if tariff is None else (
            tariff.tariff_id, tariff.energy_price, tariff.service_price, tariff.initial_price,
            tariff.currency, tariff.vat)
        latest = self._conn.execute(
            "SELECT id, tariff_id, energy_price, service_price, initial_price, currency, vat "
            "FROM tariff_history WHERE connector_id=? ORDER BY id DESC LIMIT 1",
            (connector_id,)).fetchone()
        if latest is not None and tuple(latest[1:]) == key:
            self._conn.execute("UPDATE tariff_history SET last_seen_utc=? WHERE id=?",
                               (now, latest[0]))
            return
        effective = None if tariff is None else tariff.effective_date
        self._conn.execute(
            "INSERT INTO tariff_history(connector_id, tariff_id, energy_price, service_price, "
            "initial_price, currency, vat, effective_date, first_seen_utc, last_seen_utc) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)", (connector_id, *key, effective, now, now))

    def catalog_snapshots(self, connector_id: str) -> list[dict[str, object]]:
        """Every stored snapshot of one connector, oldest first, as column -> value."""
        with self._lock:
            cursor = self._conn.execute(
                "SELECT * FROM catalog_snapshots WHERE connector_id=? ORDER BY ts_utc, id",
                (connector_id,))
            columns = [d[0] for d in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]

    def has_catalog(self) -> bool:
        with self._lock:
            return self._conn.execute("SELECT 1 FROM connectors LIMIT 1").fetchone() is not None

    def catalog(self) -> list[CatalogEntry]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT c.id, c.charge_point_id, cp.display_name, cp.location_name,
                          c.connector_order, c.type, c.power_kw
                   FROM connectors c JOIN charge_points cp ON cp.id = c.charge_point_id
                   ORDER BY cp.location_name, cp.display_name, c.connector_order""").fetchall()
        return [CatalogEntry(*r) for r in rows]

    def current_tariff(self, connector_id: str) -> Tariff | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT tariff_id, energy_price, service_price, initial_price, currency, vat, "
                "effective_date FROM tariff_history WHERE connector_id=? ORDER BY id DESC LIMIT 1",
                (connector_id,)).fetchone()
        if row is None or row[0] is None:
            return None
        return Tariff(*row)

    def tariff_history(self, connector_id: str) -> list[tuple[Tariff | None, datetime, datetime]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT tariff_id, energy_price, service_price, initial_price, currency, vat, "
                "effective_date, first_seen_utc, last_seen_utc FROM tariff_history "
                "WHERE connector_id=? ORDER BY id", (connector_id,)).fetchall()
        return [(None if r[0] is None else Tariff(*r[:7]), from_db(r[7]), from_db(r[8]))
                for r in rows]

    # ----- status samples -------------------------------------------------------------

    def latest_samples(self) -> dict[str, tuple[datetime, str]]:
        """connector_id -> (ts, state) of its newest sample.

        One primary-key lookup per catalog connector, so the cost stays flat as history grows
        (a GROUP BY over every sample would scan the whole table on each poll).
        """
        with self._lock:
            ids = [r[0] for r in self._conn.execute("SELECT id FROM connectors")]
            latest = {}
            for connector_id in ids:
                row = self._conn.execute(
                    "SELECT ts_utc, state FROM samples WHERE connector_id=? "
                    "ORDER BY ts_utc DESC LIMIT 1", (connector_id,)).fetchone()
                if row is not None:
                    latest[connector_id] = (from_db(row[0]), row[1])
        return latest

    def record_status_poll(self, ts: datetime, rows_total: int, duration_ms: int,
                           samples: list[SampleWrite], transitions: list[Transition],
                           gaps: list[Gap]) -> int:
        now = to_db(ts)
        with self._lock, self._conn:
            poll_id = self._conn.execute(
                "INSERT INTO poll_log(ts_utc, kind, ok, rows_total, rows_in_scope, duration_ms) "
                "VALUES (?, 'status', 1, ?, ?, ?)",
                (now, rows_total, len(samples), duration_ms)).lastrowid
            self._conn.executemany(
                "INSERT INTO samples(poll_id, connector_id, ts_utc, state, availability, "
                "charging_state, charging_state_name, is_under_maintenance, extra_json) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                [(poll_id, s.status.connector_id, now, s.state, s.status.availability,
                  s.status.charging_state, s.status.charging_state_name,
                  _optional_int(s.status.is_under_maintenance), s.status.extra_json)
                 for s in samples])
            self._conn.executemany(
                "INSERT INTO transitions(connector_id, ts_utc, prev_state, new_state, "
                "prev_ts_utc, uncertain) VALUES (?,?,?,?,?,?)",
                [(t.connector_id, to_db(t.ts), t.prev_state, t.new_state,
                  None if t.prev_ts is None else to_db(t.prev_ts), int(t.uncertain))
                 for t in transitions])
            self._conn.executemany(
                "INSERT INTO gaps(connector_id, from_ts_utc, to_ts_utc) VALUES (?,?,?)",
                [(g.connector_id, to_db(g.from_ts), to_db(g.to_ts)) for g in gaps])
        return poll_id

    def samples(self, connector_ids: set[str], since: datetime | None = None,
                until: datetime | None = None) -> list[Sample]:
        if not connector_ids:
            return []
        window, params = _window(since, until)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT poll_id, connector_id, ts_utc, state FROM samples "
                f"WHERE connector_id IN ({_in(connector_ids)}){window} "
                f"ORDER BY ts_utc, connector_id", [*connector_ids, *params]).fetchall()
        return [Sample(r[0], r[1], from_db(r[2]), r[3]) for r in rows]

    def state_counts(self, connector_ids: set[str], since: datetime | None = None,
                     until: datetime | None = None) -> dict[str, dict[str, int]]:
        """connector_id -> state -> number of samples, aggregated in SQL (cheap for every
        site at once)."""
        if not connector_ids:
            return {}
        window, params = _window(since, until)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT connector_id, state, COUNT(*) FROM samples "
                f"WHERE connector_id IN ({_in(connector_ids)}){window} "
                f"GROUP BY connector_id, state", [*connector_ids, *params]).fetchall()
        counts: dict[str, dict[str, int]] = {}
        for connector_id, state, n in rows:
            counts.setdefault(connector_id, {})[state] = n
        return counts

    def first_sample_time(self, connector_ids: set[str]) -> datetime | None:
        if not connector_ids:
            return None
        with self._lock:
            row = self._conn.execute(
                f"SELECT MIN(ts_utc) FROM samples WHERE connector_id IN ({_in(connector_ids)})",
                list(connector_ids)).fetchone()
        return None if row[0] is None else from_db(row[0])

    def transitions(self, connector_ids: set[str], since: datetime | None = None,
                    until: datetime | None = None) -> list[Transition]:
        if not connector_ids:
            return []
        window, params = _window(since, until)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT connector_id, ts_utc, prev_state, new_state, prev_ts_utc, uncertain "
                f"FROM transitions WHERE connector_id IN ({_in(connector_ids)}){window} "
                f"ORDER BY connector_id, ts_utc, id", [*connector_ids, *params]).fetchall()
        return [Transition(r[0], from_db(r[1]), r[2], r[3],
                           None if r[4] is None else from_db(r[4]), bool(r[5]))
                for r in rows]

    def gaps(self, connector_ids: set[str], since: datetime | None = None,
             until: datetime | None = None) -> list[Gap]:
        """Gaps overlapping the window (a gap reaching into it still hides changes)."""
        if not connector_ids:
            return []
        sql, params = "", []
        if since is not None:
            sql += " AND to_ts_utc > ?"
            params.append(to_db(since))
        if until is not None:
            sql += " AND from_ts_utc < ?"
            params.append(to_db(until))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT connector_id, from_ts_utc, to_ts_utc FROM gaps "
                f"WHERE connector_id IN ({_in(connector_ids)}){sql} ORDER BY from_ts_utc",
                [*connector_ids, *params]).fetchall()
        return [Gap(r[0], from_db(r[1]), from_db(r[2])) for r in rows]

    def current_status(self, connector_ids: set[str] | None = None) -> list[CurrentStatus]:
        """Latest state of each catalog connector (or of the given ones) that has a sample."""
        latest = self.latest_samples()
        result = []
        for entry in self.catalog():
            if connector_ids is not None and entry.connector_id not in connector_ids:
                continue
            if entry.connector_id not in latest:
                continue
            sampled_at, state = latest[entry.connector_id]
            last = self._last_change(entry.connector_id)
            result.append(CurrentStatus(
                entry=entry, state=state, sampled_at=sampled_at,
                since=None if last is None else last.ts,
                since_uncertain=True if last is None else last.uncertain,
                tariff=self.current_tariff(entry.connector_id)))
        return result

    def _last_change(self, connector_id: str) -> Transition | None:
        """The connector's latest transition once short blips are absorbed, as the analysis
        reads them (`ecobox.blips`): a stay interrupted by a one-poll offline still dates
        from its plug-in. Six rows cover two blips back to back."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT connector_id, ts_utc, prev_state, new_state, prev_ts_utc, uncertain "
                "FROM transitions WHERE connector_id=? ORDER BY ts_utc DESC, id DESC LIMIT 6",
                (connector_id,)).fetchall()
        recent = [Transition(r[0], from_db(r[1]), r[2], r[3],
                             None if r[4] is None else from_db(r[4]), bool(r[5]))
                  for r in reversed(rows)]
        kept = absorb_blips(recent, DEFAULT_BLIP_MAX)
        return kept[-1] if kept else (recent[0] if recent else None)

    # ----- imported snapshots (writers run inside transaction()) ----------------------

    def add_snapshot_poll_in_tx(self, ts: datetime, rows_total: int,
                                samples: list[SampleWrite]) -> int:
        """Store one imported snapshot as a 'snapshot' poll with its samples, nothing derived."""
        self._require_tx()
        now = to_db(ts)
        poll_id = self._conn.execute(
            "INSERT INTO poll_log(ts_utc, kind, ok, rows_total, rows_in_scope) "
            "VALUES (?, ?, 1, ?, ?)", (now, POLL_SNAPSHOT, rows_total, len(samples))).lastrowid
        self._conn.executemany(
            "INSERT INTO samples(poll_id, connector_id, ts_utc, state, availability, "
            "charging_state, charging_state_name, is_under_maintenance, extra_json) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            [(poll_id, s.status.connector_id, now, s.state, s.status.availability,
              s.status.charging_state, s.status.charging_state_name,
              _optional_int(s.status.is_under_maintenance), s.status.extra_json)
             for s in samples])
        return poll_id

    def sample_window_in_tx(self, connector_id: str, first: datetime,
                            last: datetime) -> SampleWindow:
        """The samples of `connector_id` from `first` through the first one after `last`."""
        self._require_tx()
        anchor = self._conn.execute(
            "SELECT ts_utc, state FROM samples WHERE connector_id=? AND ts_utc < ? "
            "ORDER BY ts_utc DESC LIMIT 1", (connector_id, to_db(first))).fetchone()
        end = self._conn.execute(
            "SELECT ts_utc FROM samples WHERE connector_id=? AND ts_utc > ? "
            "ORDER BY ts_utc LIMIT 1", (connector_id, to_db(last))).fetchone()
        upper = to_db(last) if end is None else end[0]
        rows = self._conn.execute(
            "SELECT ts_utc, state FROM samples WHERE connector_id=? AND ts_utc >= ? "
            "AND ts_utc <= ? ORDER BY ts_utc", (connector_id, to_db(first), upper)).fetchall()
        return SampleWindow(connector_id,
                            None if anchor is None else (from_db(anchor[0]), anchor[1]),
                            [(from_db(r[0]), r[1]) for r in rows],
                            None if end is None else from_db(end[0]))

    def replace_derived_in_tx(self, window: SampleWindow, transitions: list[Transition],
                              gaps: list[Gap]) -> None:
        """Swap the transitions and gaps that the window's samples produce for new ones.

        Replaced: transitions dated on a window sample, and gaps starting at the anchor or at a
        window sample other than `end` (a gap is dated by the sample before it).
        """
        self._require_tx()
        first = to_db(window.samples[0][0])
        gaps_from = first if window.anchor is None else to_db(window.anchor[0])
        if window.end is None:
            self._conn.execute("DELETE FROM transitions WHERE connector_id=? AND ts_utc >= ?",
                               (window.connector_id, first))
            self._conn.execute("DELETE FROM gaps WHERE connector_id=? AND from_ts_utc >= ?",
                               (window.connector_id, gaps_from))
        else:
            end = to_db(window.end)
            self._conn.execute(
                "DELETE FROM transitions WHERE connector_id=? AND ts_utc >= ? AND ts_utc <= ?",
                (window.connector_id, first, end))
            self._conn.execute(
                "DELETE FROM gaps WHERE connector_id=? AND from_ts_utc >= ? AND from_ts_utc < ?",
                (window.connector_id, gaps_from, end))
        self._conn.executemany(
            "INSERT INTO transitions(connector_id, ts_utc, prev_state, new_state, "
            "prev_ts_utc, uncertain) VALUES (?,?,?,?,?,?)",
            [(t.connector_id, to_db(t.ts), t.prev_state, t.new_state,
              None if t.prev_ts is None else to_db(t.prev_ts), int(t.uncertain))
             for t in transitions])
        self._conn.executemany(
            "INSERT INTO gaps(connector_id, from_ts_utc, to_ts_utc) VALUES (?,?,?)",
            [(g.connector_id, to_db(g.from_ts), to_db(g.to_ts)) for g in gaps])

    # ----- subscriptions --------------------------------------------------------------

    def add_subscription(self, transport: str, chat_id: int | str, location_term: str | None,
                         ts: datetime) -> int:
        """Replace this conversation's subscription; other transports keep theirs."""
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM subscriptions WHERE transport=? AND chat_id=?",
                               (transport, chat_id))
            return self._conn.execute(
                "INSERT INTO subscriptions(transport, chat_id, location_term, created_utc) "
                "VALUES (?,?,?,?)", (transport, chat_id, location_term, to_db(ts))).lastrowid

    def remove_subscriptions(self, transport: str, chat_id: int | str) -> int:
        with self._lock, self._conn:
            return self._conn.execute(
                "DELETE FROM subscriptions WHERE transport=? AND chat_id=?",
                (transport, chat_id)).rowcount

    def remove_subscription(self, subscription_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM subscriptions WHERE id=?", (subscription_id,))

    def subscriptions(self) -> list[Subscription]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, transport, chat_id, location_term, created_utc FROM subscriptions "
                "ORDER BY id").fetchall()
        return [Subscription(r[0], r[1], r[2], r[3], from_db(r[4])) for r in rows]

    # ----- front-end state ------------------------------------------------------------

    def get_state(self, key: str) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT value FROM service_state WHERE key=?",
                                     (key,)).fetchone()
        return None if row is None else row[0]

    def set_state(self, key: str, value: str, ts: datetime) -> None:
        with self.transaction():
            self.set_state_in_tx(key, value, ts)

    def set_state_in_tx(self, key: str, value: str, ts: datetime) -> None:
        self._require_tx()
        self._conn.execute(
            "INSERT INTO service_state(key, value, updated_utc) VALUES (?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
            "updated_utc=excluded.updated_utc", (key, value, to_db(ts)))
