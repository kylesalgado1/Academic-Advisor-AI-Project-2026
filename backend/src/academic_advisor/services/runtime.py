"""The application services over one database, opened on first use.

An entry point (the HTTP API; later the local assistant) holds one
:class:`ServiceRuntime`. It opens the configured SQLite database when it is
first needed and builds every application service over it once. A failed
open is not remembered: the next use tries again, so creating or migrating
the database while the API runs takes effect without a restart, and the API
itself can start (and report its health) before the database exists.

Expected request failures are the ``domain.errors`` families. Failures of
the database itself (missing, not migrated, busy, locked, unreadable)
surface as :class:`PersistenceError`, which this module re-exports as part
of the services' contract; :func:`classify_failure` turns one into an
:class:`InfrastructureFailure` with a stable kind and a message that is safe
to show (no file paths, SQL, or stored values). A failed unit of work has
written nothing.
"""

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final, Self

from academic_advisor.domain import CourseCode
from academic_advisor.persistence import (
    CorruptDataError,
    Database,
    DatabaseNotFoundError,
    DatabaseUnavailableError,
    MigrationError,
    PersistenceError,
    TransactionError,
    UnsupportedSQLiteError,
)
from academic_advisor.services.advisor import AdvisorService
from academic_advisor.services.catalog_queries import CatalogQueryService
from academic_advisor.services.course_commands import CourseCommandService
from academic_advisor.services.course_transitions import CourseTransitionService
from academic_advisor.services.degree_plan import DegreePlanService
from academic_advisor.services.evidence import EmbeddingStore, EvidenceService
from academic_advisor.services.onboarding import (
    DEFAULT_STARTING_POINT_EXAMPLES,
    OnboardingService,
)
from academic_advisor.services.roadmap_view import RoadmapViewService

_MIGRATE: Final = "python -m academic_advisor.persistence migrate"

#: Onboarding's starting-course suggestions per subject (offered only when
#: the student's published catalog edition lists them).
type Examples = Mapping[str, Sequence[CourseCode]]
_DEFAULT_EXAMPLES: Final[Examples] = DEFAULT_STARTING_POINT_EXAMPLES


@dataclass(frozen=True, slots=True, kw_only=True)
class ApplicationServices:
    """Every application service, over one database."""

    catalog: CatalogQueryService
    onboarding: OnboardingService
    degree_plan: DegreePlanService
    roadmap: RoadmapViewService
    #: Read-only use here: course changes go through ``course_commands``.
    course_transitions: CourseTransitionService
    course_commands: CourseCommandService
    #: Optional cited catalog text (the passage index); never decides anything.
    evidence: EvidenceService
    embeddings: EmbeddingStore
    #: Verified facts for explanations and validation of chat proposals
    #: (read-only; never applies anything).
    advisor: AdvisorService

    @classmethod
    def over(
        cls,
        database: Database,
        *,
        starting_point_examples: Examples = _DEFAULT_EXAMPLES,
    ) -> Self:
        """Build every service; examples are onboarding's input suggestions."""
        return cls(
            catalog=CatalogQueryService(database),
            onboarding=OnboardingService(
                database, starting_point_examples=starting_point_examples
            ),
            degree_plan=DegreePlanService(database),
            roadmap=RoadmapViewService(database),
            course_transitions=CourseTransitionService(database),
            course_commands=CourseCommandService(database),
            evidence=EvidenceService(database),
            embeddings=EmbeddingStore(database),
            advisor=AdvisorService(database),
        )


class FailureKind(StrEnum):
    """Why the database could not serve a request (stable codes)."""

    #: The database file does not exist yet; it must be created (migrated).
    DATABASE_NOT_FOUND = "database_not_found"
    #: The schema is missing, outdated, newer, or not this application's.
    DATABASE_SCHEMA_NOT_CURRENT = "database_schema_not_current"
    #: This Python's SQLite cannot run the schema.
    DATABASE_UNSUPPORTED = "database_unsupported"
    #: Busy, locked, read-only, full, unreadable, or not a database.
    DATABASE_UNAVAILABLE = "database_unavailable"
    #: A stored value does not have the type or format the schema guarantees.
    STORED_DATA_INVALID = "stored_data_invalid"
    #: A defect in how the database was used (for example nested units).
    DATABASE_USAGE_ERROR = "database_usage_error"


_NOT_SERVING: Final = frozenset(
    {
        FailureKind.DATABASE_NOT_FOUND,
        FailureKind.DATABASE_SCHEMA_NOT_CURRENT,
        FailureKind.DATABASE_UNSUPPORTED,
        FailureKind.DATABASE_UNAVAILABLE,
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class InfrastructureFailure:
    """A database failure as a client may see it; nothing was written."""

    kind: FailureKind
    message: str
    #: Whether trying again later may succeed without anyone acting.
    retryable: bool

    @property
    def unavailable(self) -> bool:
        """The database cannot serve requests now (not a defect of the data)."""
        return self.kind in _NOT_SERVING


def classify_failure(error: PersistenceError) -> InfrastructureFailure:
    """The kind of a persistence failure, with a message safe to show."""
    if isinstance(error, DatabaseNotFoundError):
        return InfrastructureFailure(
            kind=FailureKind.DATABASE_NOT_FOUND,
            message=(
                f"The database has not been created yet. Create it with: {_MIGRATE}"
            ),
            retryable=False,
        )
    if isinstance(error, MigrationError):
        return InfrastructureFailure(
            kind=FailureKind.DATABASE_SCHEMA_NOT_CURRENT,
            message=(
                "The database schema is missing, outdated, or not this "
                f"application's. Upgrade it with: {_MIGRATE}"
            ),
            retryable=False,
        )
    if isinstance(error, UnsupportedSQLiteError):
        return InfrastructureFailure(
            kind=FailureKind.DATABASE_UNSUPPORTED,
            message=(
                "This Python's SQLite library cannot run the database schema "
                "(SQLite 3.34 or newer with the JSON1 functions and FTS5 is required)."
            ),
            retryable=False,
        )
    if isinstance(error, CorruptDataError):
        return InfrastructureFailure(
            kind=FailureKind.STORED_DATA_INVALID,
            message=(
                "A stored record does not have the format the database schema "
                "guarantees. Nothing was changed."
            ),
            retryable=False,
        )
    if isinstance(error, TransactionError):
        return InfrastructureFailure(
            kind=FailureKind.DATABASE_USAGE_ERROR,
            message="The database was used incorrectly. Nothing was changed.",
            retryable=False,
        )
    return InfrastructureFailure(
        kind=FailureKind.DATABASE_UNAVAILABLE,
        message=(
            "The database is busy, locked, read-only, full, or unreadable. Nothing "
            "was changed; try again shortly."
        ),
        retryable=isinstance(error, DatabaseUnavailableError),
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class Readiness:
    """Whether the services can serve requests, and what catalog data exists."""

    #: None when the database is ready.
    failure: InfrastructureFailure | None
    universities: int
    #: Published catalog editions across universities; 0 means nothing can
    #: be chosen yet (an honest empty state, not an error).
    published_catalog_editions: int

    @property
    def ready(self) -> bool:
        return self.failure is None


class ServiceRuntime:
    """Opens the database on first use and holds the services built over it."""

    __slots__ = ("_examples", "_lock", "_open", "_services")

    def __init__(
        self,
        open_database: Callable[[], Database],
        *,
        starting_point_examples: Examples = _DEFAULT_EXAMPLES,
    ) -> None:
        if not callable(open_database):
            raise TypeError("open_database must be a callable returning a Database.")
        self._open = open_database
        self._examples = starting_point_examples
        self._lock = threading.Lock()
        self._services: ApplicationServices | None = None

    @classmethod
    def for_path(cls, path: Path) -> Self:
        """The database file at ``path``; its schema must be current when used."""
        if not isinstance(path, Path):
            raise TypeError("path must be a pathlib.Path.")
        return cls(lambda: Database.open(path))

    @classmethod
    def for_database(
        cls,
        database: Database,
        *,
        starting_point_examples: Examples = _DEFAULT_EXAMPLES,
    ) -> Self:
        """An already opened database (tests, embedding)."""
        if not isinstance(database, Database):
            raise TypeError(
                "database must be an academic_advisor.persistence.Database."
            )
        return cls(lambda: database, starting_point_examples=starting_point_examples)

    def services(self) -> ApplicationServices:
        """The services; raises :class:`PersistenceError` while unusable."""
        with self._lock:
            if self._services is None:
                self._services = ApplicationServices.over(
                    self._open(), starting_point_examples=self._examples
                )
            return self._services

    def readiness(self) -> Readiness:
        """Check the database once; never raises for database failures."""
        try:
            universities = self.services().catalog.list_universities()
        except PersistenceError as error:
            return Readiness(
                failure=classify_failure(error),
                universities=0,
                published_catalog_editions=0,
            )
        return Readiness(
            failure=None,
            universities=len(universities),
            published_catalog_editions=sum(
                len(item.catalog_editions) for item in universities
            ),
        )


__all__ = [
    "ApplicationServices",
    "FailureKind",
    "InfrastructureFailure",
    "PersistenceError",
    "Readiness",
    "ServiceRuntime",
    "classify_failure",
]
