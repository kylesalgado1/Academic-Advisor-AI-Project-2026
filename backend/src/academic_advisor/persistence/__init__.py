"""Persistence: the single SQLite database, its versioned migrations,
connections, transactions, and typed repositories. This is the only
component that runs SQL.

Other components reach the database only through :class:`Database` units of
work (``read()`` / ``write()``), whose repositories take and return immutable
``academic_advisor.domain`` objects and raise its typed errors.

Table reference, invariants, and the repository map: ``docs/database.md``.
Operator commands: ``python -m academic_advisor.persistence {migrate,status}``.
"""

from academic_advisor.persistence.connection import (
    DEFAULT_BUSY_TIMEOUT_SECONDS,
    MINIMUM_SQLITE_VERSION,
    TransactionMode,
    check_sqlite_support,
    connect,
    connect_in_memory,
    transaction,
)
from academic_advisor.persistence.database import (
    Database,
    UnitOfWork,
    require_current_schema,
)
from academic_advisor.persistence.errors import (
    CorruptDataError,
    DatabaseNotFoundError,
    DatabaseUnavailableError,
    InvalidMigrationError,
    MigrationError,
    PersistenceError,
    SchemaStateError,
    TransactionError,
    UnsupportedSQLiteError,
)
from academic_advisor.persistence.migrator import (
    APPLICATION_ID,
    AppliedMigration,
    Migration,
    MigrationResult,
    MigrationStatus,
    apply_migrations,
    load_migrations,
    migrate_database,
    read_migration_status,
)
from academic_advisor.persistence.repositories import (
    ActionRequestRepository,
    AuditRepository,
    CatalogPublicationRepository,
    CatalogRepository,
    EvidenceRepository,
    PassageIndexRepository,
    PlanRepository,
    ProvenanceRepository,
    SourceWrite,
    StudentRepository,
)
from academic_advisor.persistence.repositories._session import Clock
from academic_advisor.persistence.timestamps import (
    format_timestamp,
    parse_timestamp,
    utc_now,
)

__all__ = [
    "APPLICATION_ID",
    "DEFAULT_BUSY_TIMEOUT_SECONDS",
    "MINIMUM_SQLITE_VERSION",
    "ActionRequestRepository",
    "AppliedMigration",
    "AuditRepository",
    "CatalogPublicationRepository",
    "CatalogRepository",
    "Clock",
    "CorruptDataError",
    "Database",
    "DatabaseNotFoundError",
    "DatabaseUnavailableError",
    "EvidenceRepository",
    "InvalidMigrationError",
    "Migration",
    "MigrationError",
    "MigrationResult",
    "MigrationStatus",
    "PassageIndexRepository",
    "PersistenceError",
    "PlanRepository",
    "ProvenanceRepository",
    "SchemaStateError",
    "SourceWrite",
    "StudentRepository",
    "TransactionError",
    "TransactionMode",
    "UnitOfWork",
    "UnsupportedSQLiteError",
    "apply_migrations",
    "check_sqlite_support",
    "connect",
    "connect_in_memory",
    "format_timestamp",
    "load_migrations",
    "migrate_database",
    "parse_timestamp",
    "read_migration_status",
    "require_current_schema",
    "transaction",
    "utc_now",
]
