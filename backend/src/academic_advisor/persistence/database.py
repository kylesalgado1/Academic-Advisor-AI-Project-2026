"""The typed entry point to the database: units of work over repositories.

::

    database = Database.open(settings.database_path)
    with database.read() as uow:
        plan = uow.plans.get(student_id)
    with database.write() as uow:
        uow.students.require_progress_version(student_id, expected_version)
        uow.actions.decide(student_id, request_id, ActionStatus.APPLIED)
        uow.plans.select_program(student_id, SelectionRole.MAJOR, edition_id, ...)

A unit of work is one transaction on one connection. ``read()`` opens a
deferred transaction with writes switched off (``PRAGMA query_only``), so all
of its queries see one consistent snapshot. ``write()`` takes the write lock
up front (``BEGIN IMMEDIATE``), so checks and the writes that follow them
cannot interleave with another writer. The block commits when it completes
and rolls back everything when it raises. A repository refuses to run after
its unit has ended. Callers never handle SQL or a connection.
"""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Final, Self

from academic_advisor.persistence.connection import (
    DEFAULT_BUSY_TIMEOUT_SECONDS,
    connect,
    transaction,
)
from academic_advisor.persistence.errors import (
    PersistenceError,
    SchemaStateError,
    TransactionError,
)
from academic_advisor.persistence.migrator import read_migration_status
from academic_advisor.persistence.repositories._errors import translate_error
from academic_advisor.persistence.repositories._session import Clock, Session
from academic_advisor.persistence.repositories.actions import ActionRequestRepository
from academic_advisor.persistence.repositories.audits import AuditRepository
from academic_advisor.persistence.repositories.catalog import CatalogRepository
from academic_advisor.persistence.repositories.evidence import EvidenceRepository
from academic_advisor.persistence.repositories.passages import PassageIndexRepository
from academic_advisor.persistence.repositories.plans import PlanRepository
from academic_advisor.persistence.repositories.provenance import ProvenanceRepository
from academic_advisor.persistence.repositories.publication import (
    CatalogPublicationRepository,
)
from academic_advisor.persistence.repositories.students import StudentRepository
from academic_advisor.persistence.timestamps import utc_now

_MIGRATE_HINT: Final = "run: python -m academic_advisor.persistence migrate"


class UnitOfWork:
    """The repositories of one transaction."""

    __slots__ = (
        "_session",
        "actions",
        "audits",
        "catalog",
        "evidence",
        "passages",
        "plans",
        "provenance",
        "publication",
        "students",
    )

    def __init__(self, session: Session) -> None:
        self._session = session
        self.catalog = CatalogRepository(session)
        self.provenance = ProvenanceRepository(session)
        self.students = StudentRepository(session)
        self.plans = PlanRepository(session)
        self.evidence = EvidenceRepository(session)
        self.actions = ActionRequestRepository(session)
        self.audits = AuditRepository(session)
        self.publication = CatalogPublicationRepository(session)
        self.passages = PassageIndexRepository(session)

    @property
    def writable(self) -> bool:
        return self._session.writable

    def now(self) -> datetime:
        """The database clock, as used for the timestamps this unit writes."""
        return self._session.now()


class Database:
    """Opens units of work; the only way other components reach the database.

    Create it with :meth:`open` (a database file; each unit of work uses its
    own connection, so units may run in different threads) or with
    :meth:`from_connection` (one existing connection, for example an
    in-memory database in tests; not for concurrent use).
    """

    __slots__ = ("_clock", "_connect", "_owns_connections")

    def __init__(
        self,
        connect_unit: Callable[[], sqlite3.Connection],
        *,
        owns_connections: bool,
        clock: Clock = utc_now,
    ) -> None:
        if not callable(clock):
            raise TypeError("clock must be a callable returning aware datetimes.")
        self._connect = connect_unit
        self._owns_connections = owns_connections
        self._clock = clock

    @classmethod
    def open(
        cls,
        path: Path,
        *,
        clock: Clock = utc_now,
        busy_timeout: float = DEFAULT_BUSY_TIMEOUT_SECONDS,
    ) -> Self:
        """Use the database file at ``path``; its schema must be current."""
        resolved = path.expanduser().resolve()
        with closing(connect(resolved, busy_timeout=busy_timeout)) as connection:
            require_current_schema(connection)
        return cls(
            lambda: connect(resolved, busy_timeout=busy_timeout),
            owns_connections=True,
            clock=clock,
        )

    @classmethod
    def from_connection(
        cls, connection: sqlite3.Connection, *, clock: Clock = utc_now
    ) -> Self:
        """Use one connection from ``connect`` or ``connect_in_memory``."""
        require_current_schema(connection)
        return cls(lambda: connection, owns_connections=False, clock=clock)

    @contextmanager
    def read(self) -> Iterator[UnitOfWork]:
        """A read-only unit of work over one consistent snapshot."""
        with self._unit(writable=False) as unit:
            yield unit

    @contextmanager
    def write(self) -> Iterator[UnitOfWork]:
        """A unit of work whose writes commit together or not at all."""
        with self._unit(writable=True) as unit:
            yield unit

    @contextmanager
    def _unit(self, *, writable: bool) -> Iterator[UnitOfWork]:
        connection = self._connect()
        try:
            if connection.in_transaction:
                # Checked before any PRAGMA so an outer unit is left untouched.
                raise TransactionError(
                    "A unit of work is already open on this connection; units "
                    "of work do not nest."
                )
            session = Session(connection, writable=writable, clock=self._clock)
            try:
                if not writable:
                    connection.execute("PRAGMA query_only = ON")
                try:
                    with transaction(
                        connection, mode="immediate" if writable else "deferred"
                    ):
                        yield UnitOfWork(session)
                finally:
                    session.close()
                    if not writable:
                        connection.execute("PRAGMA query_only = OFF")
            except sqlite3.Error as exc:
                raise translate_error(exc) from exc
        finally:
            if self._owns_connections:
                connection.close()


def require_current_schema(connection: sqlite3.Connection) -> None:
    """Refuse connections that cannot safely run the repositories."""
    if connection.autocommit is not True:
        raise TransactionError(
            "Repositories need a connection opened with autocommit=True "
            "(use academic_advisor.persistence.connect)."
        )
    if connection.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise PersistenceError("Repositories need foreign key enforcement enabled.")
    status = read_migration_status(connection)
    if not status.applied:
        raise SchemaStateError(f"The database has no schema yet; {_MIGRATE_HINT}.")
    if not status.is_current:
        raise SchemaStateError(
            f"The database schema is at version {status.current_version} of "
            f"{status.latest_version}; {_MIGRATE_HINT}."
        )
