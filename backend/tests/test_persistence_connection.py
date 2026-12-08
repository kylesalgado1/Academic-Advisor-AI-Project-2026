import os
import sqlite3
import stat
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import cast

from academic_advisor.persistence import (
    DatabaseNotFoundError,
    PersistenceError,
    TransactionError,
    UnsupportedSQLiteError,
    check_sqlite_support,
    connect,
    connect_in_memory,
    format_timestamp,
    parse_timestamp,
    transaction,
    utc_now,
)
from tests.synthetic_catalog import insert, migrated_database, rows, scalar


class ConnectTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def test_missing_database_is_not_created_implicitly(self) -> None:
        path = self.directory / "missing.sqlite3"
        with self.assertRaisesRegex(DatabaseNotFoundError, "missing.sqlite3"):
            connect(path)
        self.assertFalse(path.exists())

    def test_create_makes_private_directories_and_file(self) -> None:
        path = self.directory / "data" / "advisor.sqlite3"
        with closing(connect(path, create=True)) as connection:
            self.assertEqual(scalar(connection, "PRAGMA foreign_keys"), 1)
        self.assertTrue(path.is_file())
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode) & 0o077, 0)
            self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode) & 0o077, 0)

    def test_existing_file_permissions_are_left_alone(self) -> None:
        path = self.directory / "existing.sqlite3"
        path.touch(mode=0o644)
        before = path.stat().st_mode
        with closing(connect(path, create=True)):
            pass
        self.assertEqual(path.stat().st_mode, before)

    def test_relative_special_names_are_ordinary_files(self) -> None:
        previous = Path.cwd()
        os.chdir(self.directory)
        self.addCleanup(os.chdir, previous)
        with closing(connect(Path(":memory:"), create=True)):
            pass
        self.assertTrue((self.directory / ":memory:").is_file())

    def test_rejects_directories_and_non_database_files(self) -> None:
        with self.assertRaisesRegex(PersistenceError, "is a directory"):
            connect(self.directory)
        text_file = self.directory / "notes.txt"
        text_file.write_text("this is not an SQLite database, just some notes\n" * 4)
        with self.assertRaisesRegex(PersistenceError, "Not a usable SQLite database"):
            connect(text_file)

    def test_connections_enforce_foreign_keys_in_autocommit_mode(self) -> None:
        with closing(connect_in_memory()) as connection:
            self.assertIs(connection.autocommit, True)
            self.assertFalse(connection.in_transaction)
            self.assertEqual(scalar(connection, "PRAGMA foreign_keys"), 1)
            connection.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
            connection.execute("CREATE TABLE child (parent_id REFERENCES parent (id))")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
                connection.execute("INSERT INTO child VALUES (1)")

    def test_this_platform_supports_the_schema(self) -> None:
        with closing(connect_in_memory()) as connection:
            check_sqlite_support(connection)
        self.assertGreaterEqual(sqlite3.sqlite_version_info, (3, 34, 0))


class _NoFts5:
    """A connection whose SQLite reports that FTS5 is not compiled in."""

    def __init__(self, real: sqlite3.Connection) -> None:
        self.real = real

    def execute(self, sql: str, *parameters: object) -> sqlite3.Cursor:
        if "ENABLE_FTS5" in sql:
            return self.real.execute("SELECT 0")
        return self.real.execute(sql, *parameters)  # type: ignore[arg-type]


class Fts5SupportTests(unittest.TestCase):
    def test_a_build_without_fts5_is_refused_with_a_clear_message(self) -> None:
        with (
            closing(connect_in_memory()) as connection,
            self.assertRaisesRegex(UnsupportedSQLiteError, "FTS5"),
        ):
            check_sqlite_support(cast(sqlite3.Connection, _NoFts5(connection)))


class TransactionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.connection = connect_in_memory()
        self.addCleanup(self.connection.close)
        self.connection.execute("CREATE TABLE item (name TEXT NOT NULL UNIQUE)")

    def names(self) -> list[tuple[object, ...]]:
        return rows(self.connection, "SELECT name FROM item ORDER BY name")

    def test_commits_when_the_block_succeeds(self) -> None:
        with transaction(self.connection) as connection:
            self.assertTrue(connection.in_transaction)
            connection.execute("INSERT INTO item VALUES ('a')")
            connection.execute("INSERT INTO item VALUES ('b')")
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.names(), [("a",), ("b",)])

    def test_rolls_back_every_write_when_a_statement_fails(self) -> None:
        with (
            self.assertRaises(sqlite3.IntegrityError),
            transaction(self.connection) as connection,
        ):
            connection.execute("INSERT INTO item VALUES ('a')")
            connection.execute("INSERT INTO item VALUES ('a')")
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.names(), [])

    def test_rolls_back_on_application_errors_too(self) -> None:
        with self.assertRaisesRegex(ValueError, "abort"), transaction(self.connection):
            self.connection.execute("INSERT INTO item VALUES ('a')")
            raise ValueError("abort")
        self.assertEqual(self.names(), [])

    def test_rolls_back_when_the_commit_itself_fails(self) -> None:
        self.connection.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
        self.connection.execute(
            "CREATE TABLE child (parent_id REFERENCES parent (id) "
            "DEFERRABLE INITIALLY DEFERRED)"
        )
        with (
            self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"),
            transaction(self.connection),
        ):
            self.connection.execute("INSERT INTO item VALUES ('kept only if valid')")
            self.connection.execute("INSERT INTO child VALUES (42)")
        self.assertFalse(self.connection.in_transaction)
        self.assertEqual(self.names(), [])
        self.assertEqual(scalar(self.connection, "SELECT count(*) FROM child"), 0)

    def test_refuses_nested_transactions(self) -> None:
        with transaction(self.connection):
            self.connection.execute("INSERT INTO item VALUES ('outer')")
            with (
                self.assertRaisesRegex(TransactionError, "already active"),
                transaction(self.connection),
            ):
                pass
        self.assertEqual(self.names(), [("outer",)])

    def test_refuses_legacy_transaction_control(self) -> None:
        with (
            closing(sqlite3.connect(":memory:")) as legacy,
            self.assertRaisesRegex(TransactionError, "autocommit=True"),
            transaction(legacy),
        ):
            pass

    def test_immediate_mode_takes_the_write_lock_up_front(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "lock.sqlite3"
            with (
                closing(connect(path, create=True)) as first,
                closing(connect(path, busy_timeout=0.05)) as second,
            ):
                with (
                    transaction(first, mode="immediate"),
                    self.assertRaisesRegex(sqlite3.OperationalError, "locked"),
                ):
                    second.execute("BEGIN IMMEDIATE")
                with transaction(second, mode="deferred"):
                    self.assertTrue(second.in_transaction)


class TimestampTests(unittest.TestCase):
    def test_formats_aware_datetimes_as_canonical_utc_text(self) -> None:
        moment = datetime(2091, 3, 4, 5, 6, 7, 891_999, tzinfo=UTC)
        self.assertEqual(format_timestamp(moment), "2091-03-04T05:06:07.891Z")
        pacific = timezone(timedelta(hours=-8))
        self.assertEqual(
            format_timestamp(datetime(2091, 1, 1, 0, 0, tzinfo=pacific)),
            "2091-01-01T08:00:00.000Z",
        )

    def test_rejects_naive_datetimes(self) -> None:
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            format_timestamp(datetime(2091, 1, 1))  # noqa: DTZ001

    def test_parse_round_trips_and_rejects_other_spellings(self) -> None:
        text = "2091-12-31T23:59:59.999Z"
        self.assertEqual(format_timestamp(parse_timestamp(text)), text)
        self.assertEqual(parse_timestamp(text).tzinfo, UTC)
        for invalid in (
            "2091-12-31T23:59:59Z",
            "2091-12-31 23:59:59.999Z",
            "2091-12-31T23:59:59.999+00:00",
            "2091-02-30T00:00:00.000Z",
            "garbage",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_timestamp(invalid)

    def test_utc_now_is_aware(self) -> None:
        self.assertEqual(utc_now().utcoffset(), timedelta(0))


class TimestampColumnTests(unittest.TestCase):
    def setUp(self) -> None:
        self.connection = migrated_database()
        self.addCleanup(self.connection.close)

    def insert_student(self, created_at: str) -> int:
        return insert(
            self.connection, "student", created_at=created_at, updated_at=created_at
        )

    def test_every_millisecond_value_is_accepted(self) -> None:
        # Regression: comparing milliseconds after a date modifier rejected
        # roughly 4 in 1000 valid values because of floating-point rounding.
        base = datetime(2091, 11, 6, 22, 21, 13, tzinfo=UTC)
        for millisecond in range(1000):
            moment = base + timedelta(milliseconds=millisecond)
            with self.subTest(millisecond=millisecond):
                self.insert_student(format_timestamp(moment))
        self.assertEqual(scalar(self.connection, "SELECT count(*) FROM student"), 1000)

    def test_generated_timestamps_are_accepted(self) -> None:
        for _ in range(50):
            self.insert_student(format_timestamp(utc_now()))
        default_id = insert(self.connection, "student")
        created = scalar(
            self.connection,
            "SELECT created_at FROM student WHERE student_id = ?",
            (default_id,),
        )
        self.assertIsInstance(created, str)
        self.assertEqual(format_timestamp(parse_timestamp(str(created))), created)

    def test_invalid_timestamps_are_rejected(self) -> None:
        for invalid in (
            "2091-02-29T00:00:00.000Z",
            "2091-04-31T00:00:00.000Z",
            "2091-01-01T24:00:00.000Z",
            "2091-01-01T10:60:00.000Z",
            "2091-01-01T10:00:60.000Z",
            "2091-13-01T00:00:00.000Z",
            "2091-01-01T10:00:00Z",
            "2091-01-01 10:00:00.000Z",
            "2091-01-01T10:00:00.000+00:00",
            "",
            "garbage",
        ):
            with (
                self.subTest(invalid=invalid),
                self.assertRaisesRegex(sqlite3.IntegrityError, "CHECK"),
            ):
                self.insert_student(invalid)


if __name__ == "__main__":
    unittest.main()
