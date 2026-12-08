"""SQLite connections configured for this application, and transactions.

Every connection enforces foreign keys and runs in autocommit mode, so the
only transactions are the explicit ones opened with :func:`transaction`. The
schema needs SQLite 3.34 or newer with the JSON1 functions and FTS5 (the
full-text index of the optional catalog-text retrieval); standard Python
builds include both.
"""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Final, Literal

from academic_advisor.persistence.errors import (
    DatabaseNotFoundError,
    PersistenceError,
    TransactionError,
    UnsupportedSQLiteError,
)

type TransactionMode = Literal["deferred", "immediate", "exclusive"]

MINIMUM_SQLITE_VERSION: Final = (3, 34, 0)
DEFAULT_BUSY_TIMEOUT_SECONDS: Final = 5.0

# The database holds student records: new files and directories are private.
_FTS5_CHECK: Final = "SELECT sqlite_compileoption_used('ENABLE_FTS5')"
_PRIVATE_FILE_MODE: Final = 0o600
_PRIVATE_DIRECTORY_MODE: Final = 0o700
_BEGIN: Final[dict[TransactionMode, str]] = {
    "deferred": "BEGIN DEFERRED",
    "immediate": "BEGIN IMMEDIATE",
    "exclusive": "BEGIN EXCLUSIVE",
}


def check_sqlite_support(connection: sqlite3.Connection) -> None:
    """Raise :class:`UnsupportedSQLiteError` unless the schema can run here."""
    if sqlite3.sqlite_version_info < MINIMUM_SQLITE_VERSION:
        required = ".".join(str(part) for part in MINIMUM_SQLITE_VERSION)
        raise UnsupportedSQLiteError(
            f"SQLite {required} or newer is required; this Python uses "
            f"SQLite {sqlite3.sqlite_version}."
        )
    try:
        connection.execute("SELECT json_valid('{}')").fetchone()
    except sqlite3.OperationalError as exc:
        raise UnsupportedSQLiteError(
            "This SQLite build lacks the JSON1 functions that the schema uses."
        ) from exc
    if connection.execute(_FTS5_CHECK).fetchone() != (1,):
        raise UnsupportedSQLiteError(
            "This SQLite build lacks FTS5, which the passage index uses."
        )


def connect(
    path: Path,
    *,
    create: bool = False,
    busy_timeout: float = DEFAULT_BUSY_TIMEOUT_SECONDS,
) -> sqlite3.Connection:
    """Open the database file at ``path`` with foreign keys enforced.

    A missing file raises :class:`DatabaseNotFoundError` unless ``create`` is
    true; then missing directories and the file are created with owner-only
    permissions. Relative paths resolve against the working directory, so an
    SQLite special name such as ``:memory:`` is always treated as a file name.
    """
    resolved = path.expanduser().resolve()
    if resolved.is_dir():
        raise PersistenceError(f"Database path is a directory: {resolved}")
    if not resolved.exists():
        if not create:
            raise DatabaseNotFoundError(f"Database not found: {resolved}")
        _create_private_file(resolved)
    try:
        connection = sqlite3.connect(resolved, autocommit=True, timeout=busy_timeout)
    except sqlite3.Error as exc:
        raise PersistenceError(f"Cannot open database {resolved}: {exc}") from exc
    return _configured(connection)


def connect_in_memory() -> sqlite3.Connection:
    """Open a private, empty in-memory database configured like :func:`connect`."""
    return _configured(sqlite3.connect(":memory:", autocommit=True))


@contextmanager
def transaction(
    connection: sqlite3.Connection, *, mode: TransactionMode = "immediate"
) -> Iterator[sqlite3.Connection]:
    """Run the ``with`` block in one transaction.

    Commits when the block completes and rolls back when it raises (or when
    the commit itself fails), then re-raises. ``immediate``, the default,
    takes the write lock up front, which avoids lock-upgrade deadlocks between
    concurrent writers. Nesting is refused instead of silently joining an
    outer transaction.
    """
    if connection.autocommit is not True:
        raise TransactionError(
            "Transactions need a connection opened with autocommit=True "
            "(use academic_advisor.persistence.connect)."
        )
    if connection.in_transaction:
        raise TransactionError("A transaction is already active on this connection.")
    connection.execute(_BEGIN[mode])
    try:
        yield connection
        connection.execute("COMMIT")
    except BaseException:
        if _transaction_open(connection):
            connection.execute("ROLLBACK")
        raise


def _transaction_open(connection: sqlite3.Connection) -> bool:
    # A function call re-reads the state that statements above may have
    # changed; an inline check would be narrowed away by the type checker.
    return connection.in_transaction


def _configured(connection: sqlite3.Connection) -> sqlite3.Connection:
    try:
        check_sqlite_support(connection)
        try:
            # Reads the file header, so a file that is not a database fails
            # here instead of in the middle of later work.
            connection.execute("PRAGMA schema_version").fetchone()
        except sqlite3.DatabaseError as exc:
            raise PersistenceError(f"Not a usable SQLite database: {exc}") from exc
        connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone() != (1,):
            raise UnsupportedSQLiteError(
                "This SQLite build cannot enforce foreign keys."
            )
    except BaseException:
        connection.close()
        raise
    return connection


def _create_private_file(path: Path) -> None:
    try:
        path.parent.mkdir(mode=_PRIVATE_DIRECTORY_MODE, parents=True, exist_ok=True)
        descriptor = os.open(
            path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _PRIVATE_FILE_MODE
        )
    except FileExistsError:
        return  # Created concurrently; SQLite opens the existing file.
    except OSError as exc:
        raise PersistenceError(f"Cannot create database file {path}: {exc}") from exc
    os.close(descriptor)
