import os
import sqlite3
from contextlib import contextmanager

PRODUCT = "M-01"
WAREHOUSE = "W-01"


def ensure_browser_requests(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS browser_requests (
            client_key TEXT PRIMARY KEY NOT NULL,
            request_id TEXT NOT NULL UNIQUE REFERENCES requests(request_id)
        ) STRICT
    """)


@contextmanager
def transaction(path=None, *, write=False):
    """Give each operation its own connection and one transaction."""
    conn = connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def connect(path=None):
    if path is None:
        path = os.environ.get("STOCK_DB", "stock.db")
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn
