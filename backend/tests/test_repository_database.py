"""Database facade, units of work, transactions, and error translation."""

import re
import sqlite3
import tempfile
import threading
from datetime import datetime
from importlib import resources
from pathlib import Path

from academic_advisor.domain import (
    ConfirmationRequiredError,
    ConflictError,
    DuplicateRecordError,
    InvalidInputError,
    OnboardingPurpose,
    StudentId,
    TermSeason,
)
from academic_advisor.persistence import (
    CorruptDataError,
    Database,
    DatabaseNotFoundError,
    DatabaseUnavailableError,
    PersistenceError,
    SchemaStateError,
    TransactionError,
    apply_migrations,
    connect_in_memory,
    migrate_database,
)
from academic_advisor.persistence.repositories._errors import (
    TRIGGER_ERRORS,
    translate_error,
)
from academic_advisor.persistence.repositories._rows import Row
from tests.repository_fixtures import Clock, RepositoryTestCase
from tests.synthetic_catalog import insert, migrated_database, scalar


def _student_count(connection: sqlite3.Connection) -> int:
    count = scalar(connection, "SELECT count(*) FROM student")
    if not isinstance(count, int):
        raise TypeError(count)
    return count


class DatabaseConstructionTests(RepositoryTestCase):
    def test_refuses_connections_that_cannot_run_the_repositories(self) -> None:
        blank = connect_in_memory()
        self.addCleanup(blank.close)
        with self.assertRaises(SchemaStateError):
            Database.from_connection(blank)
        partial = connect_in_memory()
        self.addCleanup(partial.close)
        apply_migrations(partial, target_version=1)
        with self.assertRaises(SchemaStateError) as pending:
            Database.from_connection(partial)
        self.assertIn("version 1 of 6", str(pending.exception))
        legacy = sqlite3.connect(":memory:")
        self.addCleanup(legacy.close)
        with self.assertRaises(TransactionError):
            Database.from_connection(legacy)
        unenforced = migrated_database()
        self.addCleanup(unenforced.close)
        unenforced.execute("PRAGMA foreign_keys = OFF")
        with self.assertRaises(PersistenceError):
            Database.from_connection(unenforced)
        with self.assertRaises(TypeError):
            Database(lambda: self.connection, owns_connections=False, clock=None)  # type: ignore[arg-type]

    def test_open_uses_one_connection_per_unit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.sqlite3"
            with self.assertRaises(DatabaseNotFoundError):
                Database.open(path)
            migrate_database(path)
            database = Database.open(path, clock=self.clock)
            with database.write() as unit:
                created = unit.students.create(display_name="SYNTHETIC Sam")
            with database.read() as unit:
                self.assertEqual(unit.students.get(created.student_id), created)
            # sqlite3 connections refuse use from another thread, so this only
            # works because every unit opens its own connection.
            created_elsewhere: list[StudentId] = []

            def worker() -> None:
                with database.write() as unit:
                    created_elsewhere.append(unit.students.create().student_id)

            thread = threading.Thread(target=worker)
            thread.start()
            thread.join(timeout=60)
            self.assertEqual(len(created_elsewhere), 1)
            with database.read() as unit:
                unit.students.get(created_elsewhere[0])

    def test_a_busy_database_is_reported_as_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.sqlite3"
            migrate_database(path)
            holder = Database.open(path)
            waiter = Database.open(path, busy_timeout=0.05)
            with holder.write() as unit:
                unit.students.create()
                with self.assertRaises(DatabaseUnavailableError):  # noqa: SIM117
                    with waiter.write():
                        self.fail("the write lock should be held")
                with waiter.read() as reader:  # readers are not blocked (WAL)
                    self.assertEqual(reader.catalog.list_universities(), ())


class UnitOfWorkTests(RepositoryTestCase):
    def test_write_units_commit_and_failed_units_roll_back(self) -> None:
        before = _student_count(self.connection)
        with self.write() as unit:
            unit.students.create()
        self.assertEqual(_student_count(self.connection), before + 1)
        with self.assertRaises(RuntimeError), self.write() as unit:
            unit.students.create()
            unit.students.create()
            raise RuntimeError("SYNTHETIC failure")
        self.assertEqual(_student_count(self.connection), before + 1)
        self.assertFalse(self.connection.in_transaction)

    def test_read_units_cannot_write(self) -> None:
        with self.read() as unit:
            self.assertFalse(unit.writable)
            with self.assertRaises(TransactionError):
                unit.students.create()
            with self.assertRaises(sqlite3.OperationalError):
                insert(self.connection, "student")  # query_only backs it up
        self.assertEqual(scalar(self.connection, "PRAGMA query_only"), 0)
        with self.write() as unit:
            self.assertTrue(unit.writable)
            unit.students.create()

    def test_repositories_refuse_to_work_after_their_unit(self) -> None:
        with self.write() as unit:
            student = unit.students.create().student_id
        with self.assertRaises(TransactionError):
            unit.students.get(student)
        with self.assertRaises(TransactionError):
            unit.students.create()
        self.assertFalse(self.connection.in_transaction)

    def test_units_do_not_nest_on_one_connection(self) -> None:
        with self.write(), self.assertRaises(TransactionError):  # noqa: SIM117
            with self.read():
                self.fail("nested unit opened")
        with self.read(), self.assertRaises(TransactionError):  # noqa: SIM117
            with self.write():
                self.fail("nested unit opened")
        with self.read() as outer:
            with self.assertRaises(TransactionError), self.read():
                self.fail("nested unit opened")
            # The refused inner unit left the outer unit's write guard in place.
            self.assertEqual(scalar(self.connection, "PRAGMA query_only"), 1)
            self.assertEqual(
                outer.catalog.get_university(self.university).key, self.catalog.key
            )

    def test_the_database_clock_stamps_writes(self) -> None:
        clock = Clock(datetime(2091, 3, 4, 5, 6, 7, 891234, tzinfo=self.clock().tzinfo))
        database = Database.from_connection(self.connection, clock=clock)
        with database.write() as unit:
            self.assertEqual(unit.now(), clock())
            created = unit.students.create()
        self.assertEqual(created.created_at, clock().replace(microsecond=891000))
        naive = Database.from_connection(
            self.connection,
            clock=lambda: datetime(2091, 1, 1),  # noqa: DTZ001 - deliberately naive
        )
        with self.assertRaises(PersistenceError), naive.write() as unit:
            unit.students.create()

    def test_each_repository_write_is_atomic_on_its_own(self) -> None:
        """A failing multi-statement write is undone even if the unit commits."""
        student = self.new_student()
        with self.write() as unit:
            session = unit.students.start_onboarding(student, OnboardingPurpose.INITIAL)
        self.connection.execute(
            "CREATE TEMP TRIGGER synthetic_failure BEFORE UPDATE OF onboarding_status "
            "ON main.student BEGIN SELECT RAISE(ABORT, 'SYNTHETIC failure'); END"
        )
        self.addCleanup(
            self.connection.execute, "DROP TRIGGER IF EXISTS temp.synthetic_failure"
        )
        with self.write() as unit:
            with self.assertRaises(ConflictError):
                unit.students.complete_onboarding(
                    student, session.onboarding_session_id
                )
            unit.students.set_display_name(student, "SYNTHETIC Sam")
        with self.read() as unit:
            reopened = unit.students.get_onboarding_session(
                student, session.onboarding_session_id
            )
            profile = unit.students.get(student)
        self.assertTrue(reopened.is_open)
        self.assertEqual(profile.display_name, "SYNTHETIC Sam")


class ErrorTranslationTests(RepositoryTestCase):
    def failure(self, sql: str, parameters: tuple[object, ...] = ()) -> sqlite3.Error:
        try:
            self.connection.execute(sql, parameters)
        except sqlite3.Error as exc:
            return exc
        self.fail(f"statement unexpectedly succeeded: {sql}")

    def test_constraint_failures_become_typed_errors(self) -> None:
        unique = translate_error(
            self.failure(
                "INSERT INTO university (university_key, name) VALUES (?, 'x')",
                (self.catalog.key,),
            )
        )
        self.assertIsInstance(unique, DuplicateRecordError)
        assert isinstance(unique, DuplicateRecordError)  # noqa: S101 - narrows
        self.assertEqual(unique.entity, "university")
        foreign = translate_error(
            self.failure(
                "INSERT INTO course (university_id, subject_code, catalog_number) "
                "VALUES (999, 'SYN', '1')"
            )
        )
        self.assertIsInstance(foreign, InvalidInputError)
        self.assertEqual(getattr(foreign, "code", None), "invalid_reference")
        named = translate_error(
            self.failure("INSERT INTO student (onboarding_status) VALUES ('completed')")
        )
        self.assertIsInstance(named, InvalidInputError)
        self.assertIn("student_onboarding_completion_time", str(named))
        unnamed = translate_error(
            self.failure("INSERT INTO student (display_name) VALUES ('')")
        )
        self.assertEqual(getattr(unnamed, "field", None), "display_name")
        typed = translate_error(
            self.failure(
                "INSERT INTO university (university_key, name) VALUES ('A', 'x')"
            )
        )
        self.assertEqual(getattr(typed, "field", None), "university_key")
        missing = translate_error(
            self.failure("INSERT INTO university (university_key) VALUES ('ab')")
        )
        self.assertEqual(getattr(missing, "field", None), "name")
        self.assertEqual(getattr(missing, "code", None), "required_value")

    def test_trigger_messages_map_to_their_meaning(self) -> None:
        student = self.new_student()
        known = translate_error(
            self.failure(
                "INSERT INTO course_attempt (student_id, university_id, "
                "reported_course_code, outcome, origin, action_request_id) "
                "VALUES (?, ?, 'SYN 10', 'completed', 'chat', ?)",
                (student, self.university, 999),
            )
        )
        self.assertIsInstance(known, ConfirmationRequiredError)
        self.assertEqual(getattr(known, "code", None), "confirmation_required")
        self.connection.execute(
            "CREATE TEMP TRIGGER synthetic_failure BEFORE INSERT "
            "ON main.experience_record "
            "BEGIN SELECT RAISE(ABORT, 'SYNTHETIC unknown rule'); END"
        )
        self.addCleanup(
            self.connection.execute, "DROP TRIGGER IF EXISTS temp.synthetic_failure"
        )
        unknown = translate_error(
            self.failure(
                "INSERT INTO experience_record (student_id, description, origin) "
                "VALUES (?, 'x', 'onboarding')",
                (student,),
            )
        )
        self.assertIsInstance(unknown, ConflictError)
        self.assertEqual(getattr(unknown, "code", None), "rejected_by_database")

    def test_every_mapped_trigger_message_exists_in_the_migrations(self) -> None:
        folder = resources.files("academic_advisor.persistence.migrations")
        scripts = "\n".join(
            entry.read_text(encoding="utf-8")
            for entry in folder.iterdir()
            if entry.name.endswith(".sql")
        )
        messages = set(re.findall(r"RAISE\(ABORT, '([^']+)'\)", scripts))
        self.assertTrue(set(TRIGGER_ERRORS) <= messages, set(TRIGGER_ERRORS) - messages)
        student_rules = {
            message
            for message in messages
            if any(
                word in message
                for word in ("evidence", "action_request", "plan_change", "allocat")
            )
        }
        self.assertTrue(
            student_rules <= set(TRIGGER_ERRORS), student_rules - set(TRIGGER_ERRORS)
        )

    def test_operational_failures(self) -> None:
        syntax = translate_error(self.failure("SELEC 1"))
        self.assertIs(type(syntax), PersistenceError)
        busy = sqlite3.OperationalError("database is locked")
        busy.sqlite_errorname = "SQLITE_BUSY"
        self.assertIsInstance(translate_error(busy), DatabaseUnavailableError)
        io_error = sqlite3.OperationalError("disk I/O error")
        io_error.sqlite_errorname = "SQLITE_IOERR_WRITE"
        self.assertIsInstance(translate_error(io_error), DatabaseUnavailableError)

    def test_rows_with_unexpected_types_are_reported_as_corrupt(self) -> None:
        cursor = self.connection.cursor()
        cursor.row_factory = sqlite3.Row
        raw = cursor.execute(
            "SELECT 'x' AS number, 2 AS flag, 'nope' AS stamp, 'mid' AS season, "
            "NULL AS absent, 1.5 AS real"
        ).fetchone()
        row = Row(raw)
        for accessor in (
            lambda: row.integer("number"),
            lambda: row.integer("real"),
            lambda: row.flag("flag"),
            lambda: row.timestamp("stamp"),
            lambda: row.member(TermSeason, "season"),
            lambda: row.text("absent"),
            lambda: row.blob("number"),
        ):
            with self.subTest(accessor=accessor), self.assertRaises(CorruptDataError):
                accessor()
        self.assertIsNone(row.optional_text("absent"))
        self.assertIsNone(row.optional_member(TermSeason, "absent"))
