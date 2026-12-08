"""SYNTHETIC fixtures for database tests.

Everything created here is invented test data and labeled SYNTHETIC: the
universities, the source URLs (reserved ``.invalid`` domain), the ``SYN``
course codes, the far-future catalog years (2091 onward), titles, and rules.
None of it is Sacramento State catalog data; never use it as academic data.
"""

import hashlib
import itertools
import re
import sqlite3
from collections.abc import Mapping
from typing import Final

from academic_advisor.persistence import apply_migrations, connect_in_memory

SYNTHETIC_ORIGIN: Final = "https://synthetic-catalog.invalid"
#: Fixed timestamps in the canonical format, all inside the synthetic years.
STAMP: Final = "2091-01-15T12:00:00.000Z"
LATER: Final = "2091-01-15T12:10:00.000Z"
LATEST: Final = "2091-01-15T12:20:00.000Z"

_IDENTIFIER: Final = re.compile(r"[a-z_][a-z0-9_]*")
_sequence = itertools.count(1)


def migrated_database() -> sqlite3.Connection:
    """Return a new in-memory database with every bundled migration applied."""
    connection = connect_in_memory()
    apply_migrations(connection)
    return connection


def insert(connection: sqlite3.Connection, table: str, **values: object) -> int:
    """Insert one row built from keyword arguments and return its rowid."""
    for name in (table, *values):
        if not _IDENTIFIER.fullmatch(name):
            raise ValueError(f"Unsafe SQL identifier in test fixture: {name!r}")
    if values:
        columns = ", ".join(values)
        placeholders = ", ".join("?" for _ in values)
        sql = f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"  # noqa: S608 - identifiers validated above
    else:
        sql = f"INSERT INTO {table} DEFAULT VALUES"
    rowid = connection.execute(sql, tuple(values.values())).lastrowid
    if rowid is None:
        raise RuntimeError(f"INSERT INTO {table} returned no rowid")
    return rowid


def rows(
    connection: sqlite3.Connection, sql: str, parameters: tuple[object, ...] = ()
) -> list[tuple[object, ...]]:
    """Fetch all rows of a query as plain tuples."""
    return [tuple(row) for row in connection.execute(sql, parameters).fetchall()]


def scalar(
    connection: sqlite3.Connection, sql: str, parameters: tuple[object, ...] = ()
) -> object:
    """Fetch the first column of the first row of a query."""
    row = connection.execute(sql, parameters).fetchone()
    if row is None:
        raise LookupError(f"Query returned no rows: {sql}")
    return row[0]


#: Lists the tables that hold rows: the FTS5 full-text index (a virtual table
#: and its shadow tables, some WITHOUT ROWID) is derived from ``passage``.
STORED_TABLES_SQL = (
    "SELECT name FROM sqlite_master WHERE type = 'table' "
    "AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'passage_fts%' ORDER BY name"
)


def stored_tables(connection: sqlite3.Connection) -> list[str]:
    """Every table that stores rows, by name (for whole-database snapshots)."""
    return [str(name) for (name,) in rows(connection, STORED_TABLES_SQL)]


def unique_key(prefix: str = "key") -> str:
    return f"{prefix}-{next(_sequence)}"


class SyntheticCatalog:
    """Creates SYNTHETIC catalog rows for one synthetic university."""

    def __init__(
        self, connection: sqlite3.Connection, key: str = "synthetic-university"
    ) -> None:
        self.connection = connection
        self.key = key
        self.university_id = insert(
            connection,
            "university",
            university_key=key,
            name=f"SYNTHETIC University {key} (test fixture, not a real catalog)",
        )
        content = f"<html><body>SYNTHETIC catalog page: {key}</body></html>".encode()
        document_id = insert(
            connection,
            "source_document",
            sha256=hashlib.sha256(content).hexdigest(),
            media_type="text/html",
            byte_length=len(content),
            content=content,
        )
        self.retrieval_id = insert(
            connection,
            "source_retrieval",
            university_id=self.university_id,
            source_document_id=document_id,
            requested_url=f"{SYNTHETIC_ORIGIN}/{key}/catalog",
            final_url=f"{SYNTHETIC_ORIGIN}/{key}/catalog",
            http_status=200,
            retrieved_at=STAMP,
            stated_catalog_edition="SYNTHETIC 2091-2092",
        )

    def citation(
        self, *, approved: bool = True, excerpt: str = "SYNTHETIC statement"
    ) -> int:
        values: dict[str, object] = {
            "source_retrieval_id": self.retrieval_id,
            "locator": "#synthetic-section",
            "excerpt": excerpt,
        }
        if approved:
            values |= {
                "review_decision": "approved",
                "reviewed_by": "synthetic-reviewer",
                "reviewed_at": STAMP,
            }
        return insert(self.connection, "source_citation", **values)

    def edition(self, start_year: int = 2091, *, status: str = "published") -> int:
        key = f"{start_year}-{start_year + 1}"
        values: dict[str, object] = {
            "university_id": self.university_id,
            "edition_key": key,
            "label": f"SYNTHETIC {key} Catalog",
            "start_year": start_year,
            "end_year": start_year + 1,
            "publication_status": status,
            "provenance_id": self.citation(),
        }
        if status != "draft":
            values["published_at"] = STAMP
        return insert(self.connection, "catalog_edition", **values)

    def program(self, key: str, kind: str = "major") -> int:
        return insert(
            self.connection,
            "program",
            university_id=self.university_id,
            program_key=key,
            program_kind=kind,
        )

    def program_edition(
        self,
        program_id: int,
        edition_id: int,
        kind: str = "major",
        *,
        title: str | None = None,
    ) -> int:
        return insert(
            self.connection,
            "program_edition",
            program_id=program_id,
            catalog_edition_id=edition_id,
            university_id=self.university_id,
            program_kind=kind,
            title=f"SYNTHETIC {kind} program" if title is None else title,
            degree_designation="BS" if kind == "major" else None,
            provenance_id=self.citation(),
        )

    def program_with_edition(
        self,
        edition_id: int,
        kind: str = "major",
        key: str | None = None,
        *,
        title: str | None = None,
    ) -> tuple[int, int]:
        """Return (program_id, program_edition_id)."""
        program_id = self.program(key or unique_key(f"synthetic-{kind}"), kind)
        return program_id, self.program_edition(
            program_id, edition_id, kind, title=title
        )

    def course(self, number: str, subject: str = "SYN") -> int:
        return insert(
            self.connection,
            "course",
            university_id=self.university_id,
            subject_code=subject,
            catalog_number=number,
        )

    def course_version(
        self,
        course_id: int,
        edition_id: int,
        *,
        title: str = "SYNTHETIC course",
        units_x100: int = 300,
    ) -> int:
        return insert(
            self.connection,
            "course_version",
            catalog_edition_id=edition_id,
            course_id=course_id,
            university_id=self.university_id,
            title=title,
            min_units_x100=units_x100,
            max_units_x100=units_x100,
            provenance_id=self.citation(),
        )

    def course_with_version(
        self, number: str, edition_id: int, subject: str = "SYN"
    ) -> tuple[int, int]:
        """Return (course_id, course_version_id)."""
        course_id = self.course(number, subject)
        return course_id, self.course_version(course_id, edition_id)

    def requisite_rule(
        self,
        course_version_id: int,
        edition_id: int,
        *,
        structure: str = "expression",
        status: str = "verified",
        source_text: str | None = None,
        provenance_id: int | None = None,
    ) -> int:
        return insert(
            self.connection,
            "requisite_rule",
            course_version_id=course_version_id,
            catalog_edition_id=edition_id,
            structure=structure,
            review_status=status,
            source_text=source_text,
            provenance_id=provenance_id or self.citation(),
        )

    def requisite_node(
        self,
        rule_id: int,
        edition_id: int,
        kind: str,
        *,
        parent: int | None = None,
        position: int = 0,
        course_version_id: int | None = None,
        timing: str | None = None,
        min_grade: str | None = None,
        condition_text: str | None = None,
    ) -> int:
        if kind == "course" and timing is None:
            timing = "prior"
        return insert(
            self.connection,
            "requisite_node",
            requisite_rule_id=rule_id,
            catalog_edition_id=edition_id,
            parent_node_id=parent,
            position=position,
            node_kind=kind,
            course_version_id=course_version_id,
            timing=timing,
            min_grade=min_grade,
            condition_text=condition_text,
        )

    def requirement_set(
        self,
        edition_id: int,
        scope: str,
        *,
        program_edition_id: int | None = None,
        status: str = "verified",
    ) -> int:
        return insert(
            self.connection,
            "requirement_set",
            catalog_edition_id=edition_id,
            scope=scope,
            program_edition_id=program_edition_id,
            set_key=unique_key(f"synthetic-{scope}".replace("_", "-")),
            title=f"SYNTHETIC {scope} requirements",
            review_status=status,
            provenance_id=self.citation(),
        )

    def requirement_group(
        self,
        set_id: int,
        edition_id: int,
        *,
        rule_kind: str = "all_of",
        parent: int | None = None,
        position: int = 0,
        min_count: int | None = None,
        min_units_x100: int | None = None,
        status: str = "verified",
        source_text: str | None = None,
        title: str = "SYNTHETIC requirement group",
    ) -> int:
        return insert(
            self.connection,
            "requirement_group",
            requirement_set_id=set_id,
            catalog_edition_id=edition_id,
            parent_group_id=parent,
            position=position,
            group_key=unique_key("synthetic-group"),
            title=title,
            rule_kind=rule_kind,
            min_count=min_count,
            min_units_x100=min_units_x100,
            review_status=status,
            source_text=source_text,
            provenance_id=self.citation(),
        )

    def course_option(
        self, group_id: int, edition_id: int, course_version_id: int, position: int = 0
    ) -> int:
        return insert(
            self.connection,
            "requirement_option",
            requirement_group_id=group_id,
            catalog_edition_id=edition_id,
            position=position,
            option_kind="course",
            course_version_id=course_version_id,
        )

    def overlap_policy(
        self,
        edition_id: int,
        *,
        permission: str = "allowed",
        status: str = "verified",
        policy_kind: str = "course_sharing",
        subject_set_id: int | None = None,
        subject_scope: str = "minor",
        counterpart_scope: str = "major",
        max_shared_units_x100: int | None = None,
        counterpart_program_id: int | None = None,
    ) -> int:
        return insert(
            self.connection,
            "overlap_policy",
            catalog_edition_id=edition_id,
            policy_kind=policy_kind,
            subject_set_id=subject_set_id,
            subject_scope=subject_scope,
            counterpart_scope=counterpart_scope,
            counterpart_program_id=counterpart_program_id,
            permission=permission,
            max_shared_units_x100=max_shared_units_x100,
            review_status=status,
            source_text="SYNTHETIC overlap policy statement",
            provenance_id=self.citation(approved=status == "verified"),
        )


class SyntheticStudent:
    """Creates SYNTHETIC student rows."""

    def __init__(self, connection: sqlite3.Connection, catalog: SyntheticCatalog):
        self.connection = connection
        self.catalog = catalog
        self.student_id = insert(connection, "student")

    @property
    def progress_version(self) -> int:
        value = scalar(
            self.connection,
            "SELECT progress_version FROM student WHERE student_id = ?",
            (self.student_id,),
        )
        if not isinstance(value, int):
            raise TypeError(value)
        return value

    def plan(self, edition_id: int | None) -> None:
        insert(
            self.connection,
            "student_plan",
            student_id=self.student_id,
            university_id=self.catalog.university_id,
            catalog_edition_id=edition_id,
        )

    def select(self, role: str, program_edition_id: int) -> None:
        insert(
            self.connection,
            "student_program_selection",
            student_id=self.student_id,
            selection_role=role,
            program_edition_id=program_edition_id,
            university_id=self.catalog.university_id,
        )

    def action(
        self,
        *,
        channel: str = "roadmap",
        kind: str = "mark_course_completed",
        course_id: int | None = None,
        status: str = "applied",
        proposed_by: str = "student",
        extra: Mapping[str, object] | None = None,
    ) -> int:
        """Store a proposal, then record ``status`` as its decision.

        ``decided_at`` and ``rejection_code`` in ``extra`` override the
        decision; every other key in ``extra`` overrides the proposal.
        """
        overrides = dict(extra or {})
        decision: dict[str, object] = {"status": status, "decided_at": LATER}
        if status == "rejected":
            decision["rejection_code"] = "stale_preview"
        for key in ("decided_at", "rejection_code"):
            if key in overrides:
                decision[key] = overrides.pop(key)
        values: dict[str, object] = {
            "student_id": self.student_id,
            "channel": channel,
            "proposed_by": proposed_by,
            "action_kind": kind,
            "course_id": course_id,
            "idempotency_key": unique_key("synthetic-idempotency"),
            "expected_progress_version": 0,
            "created_at": STAMP,
            "expires_at": LATEST,
        }
        request_id = insert(self.connection, "action_request", **(values | overrides))
        if status != "proposed":
            self.connection.execute(
                "UPDATE action_request "
                "SET status = ?, decided_at = ?, rejection_code = ? "
                "WHERE action_request_id = ?",
                (
                    decision["status"],
                    decision["decided_at"],
                    decision.get("rejection_code"),
                    request_id,
                ),
            )
        return request_id

    def attempt(
        self,
        course_id: int | None,
        *,
        outcome: str = "completed",
        grade: str | None = None,
        term: tuple[str, int] | None = None,
        origin: str = "onboarding",
        action_request_id: int | None = None,
        reported_code: str = "SYN 1",
        extra: Mapping[str, object] | None = None,
    ) -> int:
        values: dict[str, object] = {
            "student_id": self.student_id,
            "university_id": self.catalog.university_id,
            "course_id": course_id,
            "reported_course_code": reported_code,
            "outcome": outcome,
            "grade": grade,
            "term_season": term[0] if term else None,
            "term_year": term[1] if term else None,
            "origin": origin,
            "action_request_id": action_request_id,
            "created_at": STAMP,
            "updated_at": STAMP,
        }
        values |= dict(extra or {})
        return insert(self.connection, "course_attempt", **values)
