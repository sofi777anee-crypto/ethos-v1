"""SQLite connection helpers shared by agent storage modules."""

from contextlib import contextmanager
import sqlite3
from typing import Iterator


@contextmanager
def managed_connection(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Commit or roll back the transaction, then always close the connection.

    ``sqlite3.Connection`` used directly as a context manager only controls the
    transaction; it does not close the connection. Long-running conversations
    and scheduled tasks open many short-lived connections, so leaving them for
    garbage collection leaks file descriptors and WAL handles.
    """
    try:
        with conn:
            yield conn
    finally:
        conn.close()
