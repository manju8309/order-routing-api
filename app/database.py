
import sqlite3

from contextlib import contextmanager
from pathlib import Path

from app.config import DB_PATH, DB_TIMEOUT_SECONDS


SCHEMA = """
CREATE TABLE IF NOT EXISTS drivers (
    driver_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    licence_class TEXT NOT NULL
        CHECK (licence_class IN ('LMV', 'HMV')),
    hazmat_certified INTEGER NOT NULL
        CHECK (hazmat_certified IN (0, 1)),
    depot TEXT NOT NULL
        CHECK (depot IN ('DEL', 'BOM', 'BLR', 'HYD')),
    hours_driven_today REAL NOT NULL
        CHECK (hours_driven_today BETWEEN 0 AND 9),
    on_duty INTEGER NOT NULL
        CHECK (on_duty IN (0, 1)),
    rating REAL NOT NULL
        CHECK (rating BETWEEN 1 AND 5)
);

CREATE TABLE IF NOT EXISTS trucks (
    truck_id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    capacity_kg REAL NOT NULL
        CHECK (capacity_kg > 0),
    capacity_m3 REAL NOT NULL
        CHECK (capacity_m3 > 0),
    gvw_kg REAL NOT NULL
        CHECK (gvw_kg > 0),
    refrigerated INTEGER NOT NULL
        CHECK (refrigerated IN (0, 1)),
    hazmat_approved INTEGER NOT NULL
        CHECK (hazmat_approved IN (0, 1)),
    depot TEXT NOT NULL
        CHECK (depot IN ('DEL', 'BOM', 'BLR', 'HYD')),
    status TEXT NOT NULL
        CHECK (status IN ('available', 'maintenance'))
);

CREATE TABLE IF NOT EXISTS assignments (
    order_id TEXT PRIMARY KEY,
    order_json TEXT NOT NULL,

    driver_id TEXT NOT NULL,
    truck_id TEXT NOT NULL,
    depot TEXT NOT NULL,

    distance_km REAL NOT NULL
        CHECK (distance_km >= 0),

    estimated_hours REAL NOT NULL
        CHECK (estimated_hours > 0),

    reason TEXT NOT NULL,

    status TEXT NOT NULL DEFAULT 'assigned'
        CHECK (
            status IN (
                'assigned',
                'completed',
                'cancelled'
            )
        ),

    created_at TEXT NOT NULL
        DEFAULT CURRENT_TIMESTAMP,

    completed_at TEXT,
    cancelled_at TEXT,

    FOREIGN KEY (driver_id)
        REFERENCES drivers(driver_id),

    FOREIGN KEY (truck_id)
        REFERENCES trucks(truck_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS
    idx_active_driver
ON assignments(driver_id)
WHERE status = 'assigned';

CREATE UNIQUE INDEX IF NOT EXISTS
    idx_active_truck
ON assignments(truck_id)
WHERE status = 'assigned';

CREATE INDEX IF NOT EXISTS
    idx_assignment_status
ON assignments(status);

CREATE INDEX IF NOT EXISTS
    idx_driver_depot
ON drivers(depot);

CREATE INDEX IF NOT EXISTS
    idx_truck_depot
ON trucks(depot);

CREATE TABLE IF NOT EXISTS metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def get_connection(db_path=None):
    """Create a configured SQLite connection."""

    path = Path(
        db_path if db_path is not None else DB_PATH
    )

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    conn = sqlite3.connect(
        str(path),
        timeout=DB_TIMEOUT_SECONDS,
        isolation_level=None
    )

    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys = ON")

    conn.execute(
        f"PRAGMA busy_timeout = "
        f"{DB_TIMEOUT_SECONDS * 1000}"
    )

    return conn


@contextmanager
def read_connection(db_path=None):
    """Open and safely close a read connection."""

    conn = get_connection(db_path)

    try:
        yield conn

    finally:
        conn.close()


@contextmanager
def transaction(db_path=None):
    """Execute an atomic write transaction."""

    conn = get_connection(db_path)

    try:

        # Reserve the SQLite write lock before
        # reading resource availability.
        conn.execute("BEGIN IMMEDIATE")

        yield conn

        conn.commit()

    except Exception:

        conn.rollback()

        raise

    finally:

        conn.close()


def init_db(db_path=None):
    """Create database tables and indexes."""

    with read_connection(db_path) as conn:

        conn.execute("PRAGMA journal_mode = WAL")

        conn.executescript(SCHEMA)

    return Path(
        db_path if db_path is not None else DB_PATH
    )


def database_status(db_path=None):
    """Return database integrity and row counts."""

    with read_connection(db_path) as conn:

        integrity = conn.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        counts = {}

        for table in [
            "drivers",
            "trucks",
            "assignments",
            "metadata"
        ]:

            counts[table] = conn.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]

        return {
            "integrity": integrity,
            "counts": counts
        }


if __name__ == "__main__":

    path = init_db()

    result = database_status()

    print("\nSQLITE DATABASE INITIALIZATION")
    print("=" * 50)

    print(f"Database: {path}")

    print(
        f"Integrity check: {result['integrity']}"
    )

    for table, count in result["counts"].items():

        print(f"{table}: {count} rows")

    print("=" * 50)

    print("DATABASE INITIALIZED SUCCESSFULLY")
