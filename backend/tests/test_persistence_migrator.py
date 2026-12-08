import dataclasses
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from academic_advisor.persistence import (
    APPLICATION_ID,
    DEFAULT_BUSY_TIMEOUT_SECONDS,
    InvalidMigrationError,
    Migration,
    MigrationError,
    SchemaStateError,
    TransactionError,
    apply_migrations,
    connect,
    connect_in_memory,
    load_migrations,
    migrate_database,
    read_migration_status,
)
from academic_advisor.persistence.migrator import (
    ALLOWED_STATEMENTS,
    parse_migration,
    split_statements,
    validate_sequence,
)
from tests.synthetic_catalog import insert, rows, scalar

LEADING_KEYWORD = re.compile(r"(?:\s*--[^\n]*\n)*\s*([A-Za-z]+)")
BUNDLED_TABLES_V1 = {"university", "catalog_edition", "course", "requisite_node"}
BUNDLED_TABLES_V2 = {"student", "course_attempt", "action_request"}
BUNDLED_TABLES_V3 = {"audit_run", "requirement_allocation"}
BUNDLED_TABLES_V4 = {"source_fetch"}
BUNDLED_TABLES_V5 = {
    "candidate_review",
    "catalog_publication",
    "catalog_publication_source",
}
BUNDLED_TABLES_V6 = {
    "passage_source",
    "passage",
    "passage_fts",
    "embedding_model",
    "passage_embedding",
}


def schema_snapshot(connection: sqlite3.Connection) -> list[tuple[object, ...]]:
    return rows(
        connection,
        "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name",
    )


def table_names(connection: sqlite3.Connection) -> set[str]:
    return {
        str(name)
        for (name,) in rows(
            connection, "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }


def pragma(connection: sqlite3.Connection, name: str) -> object:
    return scalar(connection, f"PRAGMA {name}")


def synthetic_migration(version: int, sql: str, name: str = "synthetic") -> Migration:
    return parse_migration(f"{version:04d}_{name}.sql", sql)


class TemporaryDatabaseTestCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "advisor.sqlite3"

    def open(
        self, busy_timeout: float = DEFAULT_BUSY_TIMEOUT_SECONDS
    ) -> sqlite3.Connection:
        connection = connect(self.path, create=True, busy_timeout=busy_timeout)
        self.addCleanup(connection.close)
        return connection


class MigrationScriptTests(unittest.TestCase):
    def test_bundled_migrations_are_contiguous_and_named(self) -> None:
        migrations = load_migrations()
        self.assertEqual(
            [m.label for m in migrations],
            [
                "0001_catalog_and_provenance",
                "0002_student_records",
                "0003_audit_snapshots",
                "0004_source_fetch_log",
                "0005_catalog_publication",
                "0006_catalog_passage_index",
            ],
        )
        for migration in migrations:
            self.assertRegex(migration.checksum, r"^[0-9a-f]{64}$")
            self.assertTrue(migration.statements)

    def test_bundled_migrations_define_structure_and_insert_no_data(self) -> None:
        # Catalog facts may only enter through reviewed publication.
        for migration in load_migrations():
            for statement in migration.statements:
                keyword = LEADING_KEYWORD.match(statement)
                with self.subTest(migration=migration.label, statement=statement[:60]):
                    self.assertIsNotNone(keyword)
                    if keyword is not None:
                        self.assertEqual(keyword.group(1).upper(), "CREATE")

    def test_checksum_ignores_line_endings_but_detects_edits(self) -> None:
        unix = synthetic_migration(1, "CREATE TABLE t (x INTEGER);\n")
        windows = synthetic_migration(1, "CREATE TABLE t (x INTEGER);\r\n")
        edited = synthetic_migration(1, "CREATE TABLE t (x INTEGER); -- edit\n")
        self.assertEqual(unix.checksum, windows.checksum)
        self.assertNotEqual(unix.checksum, edited.checksum)

    def test_rejects_badly_named_files(self) -> None:
        for filename in (
            "1_short.sql",
            "0001-dash.sql",
            "0001_Upper.sql",
            "0000_zero.sql",
            "0001_trailing_.sql",
            "0001_name.txt",
        ):
            with (
                self.subTest(filename=filename),
                self.assertRaises(InvalidMigrationError),
            ):
                parse_migration(filename, "CREATE TABLE t (x);")

    def test_rejects_duplicate_and_missing_versions(self) -> None:
        first = synthetic_migration(1, "CREATE TABLE a (x);")
        second = synthetic_migration(2, "CREATE TABLE b (x);")
        third = synthetic_migration(3, "CREATE TABLE c (x);")
        with self.assertRaisesRegex(InvalidMigrationError, "Duplicate"):
            validate_sequence([first, dataclasses.replace(first, name="other")])
        with self.assertRaisesRegex(InvalidMigrationError, "expected 0002"):
            validate_sequence([first, third])
        with self.assertRaisesRegex(InvalidMigrationError, "expected 0001"):
            validate_sequence([second])
        self.assertEqual(validate_sequence([third, first, second])[0], first)
        self.assertEqual(validate_sequence([]), ())

    def test_rejects_transaction_control_pragmas_and_queries(self) -> None:
        for statement in (
            "BEGIN;",
            "COMMIT;",
            "END;",
            "ROLLBACK;",
            "SAVEPOINT s;",
            "RELEASE s;",
            "PRAGMA foreign_keys = OFF;",
            "ATTACH DATABASE 'x.db' AS x;",
            "VACUUM;",
            "SELECT 1;",
            "WITH x AS (SELECT 1) SELECT * FROM x;",
        ):
            script = f"CREATE TABLE ok (x);\n{statement}\n"
            with (
                self.subTest(statement=statement),
                self.assertRaisesRegex(InvalidMigrationError, "statement 2"),
            ):
                split_statements(script)

    def test_rejects_unterminated_and_empty_scripts(self) -> None:
        with self.assertRaisesRegex(InvalidMigrationError, "not terminated"):
            split_statements("CREATE TABLE a (x);\nCREATE TABLE b (x)\n")
        with self.assertRaisesRegex(InvalidMigrationError, "incomplete"):
            split_statements(
                "CREATE TRIGGER t AFTER INSERT ON a BEGIN SELECT 1;\n-- no END\n"
            )
        with self.assertRaisesRegex(InvalidMigrationError, "no SQL statements"):
            synthetic_migration(1, "-- only a comment\n/* and another */\n;\n")

    def test_splitter_respects_strings_comments_and_trigger_bodies(self) -> None:
        script = (
            "-- leading comment; with a semicolon\n"
            "CREATE TABLE a (x TEXT DEFAULT 'semi;colon');\n"
            "/* block; comment */\n"
            "CREATE TRIGGER t AFTER INSERT ON a BEGIN\n"
            "    INSERT INTO a VALUES ('inner;');\n"
            "    DELETE FROM a WHERE x = ';';\n"
            "END;\n"
            "INSERT INTO a VALUES ('done');\n"
            "-- trailing comment\n"
        )
        statements = split_statements(script)
        self.assertEqual(len(statements), 3)
        self.assertIn("'semi;colon'", statements[0])
        self.assertTrue(statements[1].endswith("END;"))
        self.assertTrue({"CREATE", "INSERT"} <= ALLOWED_STATEMENTS)

    def test_load_from_directory_ignores_other_files_and_rejects_bad_text(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            (directory / "0001_first.sql").write_text("CREATE TABLE a (x);\n")
            (directory / "README.md").write_text("not a migration")
            (directory / "0002_second.sql").write_bytes(
                b"\xef\xbb\xbfCREATE TABLE b (x);\r\n"
            )
            migrations = load_migrations(directory)
            self.assertEqual(
                [m.label for m in migrations], ["0001_first", "0002_second"]
            )
            (directory / "0003_binary.sql").write_bytes(b"CREATE TABLE \xff (x);")
            with self.assertRaisesRegex(InvalidMigrationError, "UTF-8"):
                load_migrations(directory)


class ApplyMigrationsTests(TemporaryDatabaseTestCase):
    def test_empty_database_is_migrated_to_the_latest_version(self) -> None:
        connection = self.open()
        result = apply_migrations(connection)
        latest = load_migrations()[-1].version
        self.assertEqual((result.previous_version, result.current_version), (0, latest))
        self.assertEqual([m.version for m in result.applied], [1, 2, 3, 4, 5, 6])
        self.assertEqual(pragma(connection, "user_version"), latest)
        self.assertEqual(pragma(connection, "application_id"), APPLICATION_ID)
        self.assertEqual(pragma(connection, "journal_mode"), "wal")
        self.assertEqual(pragma(connection, "foreign_keys"), 1)
        self.assertLessEqual(
            BUNDLED_TABLES_V1
            | BUNDLED_TABLES_V2
            | BUNDLED_TABLES_V3
            | BUNDLED_TABLES_V4
            | BUNDLED_TABLES_V5
            | BUNDLED_TABLES_V6,
            table_names(connection),
        )
        history = rows(connection, "SELECT version, name FROM schema_migrations")
        self.assertEqual(
            history,
            [
                (1, "catalog_and_provenance"),
                (2, "student_records"),
                (3, "audit_snapshots"),
                (4, "source_fetch_log"),
                (5, "catalog_publication"),
                (6, "catalog_passage_index"),
            ],
        )

    def test_migrated_database_contains_no_data(self) -> None:
        connection = self.open()
        apply_migrations(connection)
        # FTS5 writes its own index structure rows (passage_fts_config/_data)
        # when the index is created; the index itself holds no passage.
        tables = table_names(connection) - {"schema_migrations", "sqlite_sequence"}
        for table in {t for t in tables if not t.startswith("passage_fts_")}:
            with self.subTest(table=table):
                self.assertEqual(scalar(connection, f"SELECT count(*) FROM {table}"), 0)  # noqa: S608

    def test_reapplying_is_a_no_op_that_writes_nothing(self) -> None:
        connection = self.open()
        apply_migrations(connection)
        student_id = insert(connection, "student", display_name="SYNTHETIC")
        schema = schema_snapshot(connection)
        history = rows(connection, "SELECT * FROM schema_migrations")
        changes = connection.total_changes

        for _ in range(2):
            result = apply_migrations(connection)
            self.assertEqual(result.applied, ())
            self.assertEqual((result.previous_version, result.current_version), (6, 6))

        self.assertEqual(connection.total_changes, changes)
        self.assertEqual(schema_snapshot(connection), schema)
        self.assertEqual(rows(connection, "SELECT * FROM schema_migrations"), history)
        self.assertEqual(
            scalar(
                connection,
                "SELECT display_name FROM student WHERE student_id = ?",
                (student_id,),
            ),
            "SYNTHETIC",
        )
        self.assertEqual(pragma(connection, "foreign_keys"), 1)

    def test_reapplying_after_reopening_the_file_is_a_no_op(self) -> None:
        first = self.open()
        apply_migrations(first)
        first.close()
        result = migrate_database(self.path)
        self.assertEqual(result.applied, ())
        with closing(connect(self.path)) as reopened:
            self.assertTrue(read_migration_status(reopened).is_current)

    def test_incremental_upgrades_preserve_existing_data(self) -> None:
        connection = self.open()
        first = apply_migrations(connection, target_version=1)
        self.assertEqual(first.current_version, 1)
        self.assertLessEqual(BUNDLED_TABLES_V1, table_names(connection))
        self.assertFalse(BUNDLED_TABLES_V2 & table_names(connection))
        self.assertEqual(pragma(connection, "user_version"), 1)
        university_id = insert(
            connection, "university", university_key="synthetic-u", name="SYNTHETIC U"
        )

        second = apply_migrations(connection, target_version=2)
        self.assertEqual([m.version for m in second.applied], [2])
        third = apply_migrations(connection, target_version=3)
        self.assertEqual([m.version for m in third.applied], [3])
        self.assertFalse(BUNDLED_TABLES_V4 & table_names(connection))
        fourth = apply_migrations(connection, target_version=4)
        self.assertEqual([m.version for m in fourth.applied], [4])
        self.assertFalse(BUNDLED_TABLES_V5 & table_names(connection))
        fifth = apply_migrations(connection, target_version=5)
        self.assertEqual([m.version for m in fifth.applied], [5])
        self.assertFalse(BUNDLED_TABLES_V6 & table_names(connection))
        sixth = apply_migrations(connection)
        self.assertEqual([m.version for m in sixth.applied], [6])
        self.assertEqual(
            rows(connection, "SELECT university_id, university_key FROM university"),
            [(university_id, "synthetic-u")],
        )

    def test_target_version_zero_initializes_history_only(self) -> None:
        connection = self.open()
        result = apply_migrations(connection, target_version=0)
        self.assertEqual((result.current_version, result.applied), (0, ()))
        self.assertEqual(table_names(connection), {"schema_migrations"})
        self.assertEqual(pragma(connection, "application_id"), APPLICATION_ID)
        self.assertEqual(len(read_migration_status(connection).pending), 6)

    def test_rejects_target_versions_outside_the_known_range(self) -> None:
        connection = self.open()
        for target in (-1, 7):
            with self.subTest(target=target), self.assertRaises(InvalidMigrationError):
                apply_migrations(connection, target_version=target)
        self.assertEqual(table_names(connection), set())

    def test_refuses_to_downgrade(self) -> None:
        connection = self.open()
        apply_migrations(connection)
        with self.assertRaisesRegex(SchemaStateError, "not supported"):
            apply_migrations(connection, target_version=2)
        self.assertEqual(pragma(connection, "user_version"), 6)

    def test_works_on_in_memory_databases(self) -> None:
        with closing(connect_in_memory()) as connection:
            result = apply_migrations(connection)
            self.assertEqual(result.current_version, 6)
            self.assertEqual(pragma(connection, "journal_mode"), "memory")


class MigrationRollbackTests(TemporaryDatabaseTestCase):
    def test_failure_on_an_empty_database_leaves_no_trace(self) -> None:
        connection = self.open()
        failing = synthetic_migration(
            2,
            "CREATE TABLE synthetic_probe (x INTEGER);\n"
            "INSERT INTO synthetic_probe VALUES (1);\n"
            "INSERT INTO table_that_does_not_exist VALUES (1);\n",
            name="synthetic_failure",
        )
        with self.assertRaisesRegex(
            MigrationError, r"0002_synthetic_failure: statement 3 .*no such table"
        ):
            apply_migrations(connection, [load_migrations()[0], failing])
        self.assertEqual(schema_snapshot(connection), [])
        self.assertEqual(pragma(connection, "user_version"), 0)
        self.assertEqual(pragma(connection, "application_id"), 0)
        self.assertEqual(pragma(connection, "foreign_keys"), 1)
        self.assertFalse(connection.in_transaction)

    def test_failed_upgrade_keeps_the_previous_schema_and_data(self) -> None:
        connection = self.open()
        apply_migrations(connection)
        university_id = insert(
            connection, "university", university_key="synthetic-u", name="SYNTHETIC U"
        )
        schema = schema_snapshot(connection)
        history = rows(connection, "SELECT * FROM schema_migrations")
        failing = synthetic_migration(
            7,
            "ALTER TABLE university ADD COLUMN synthetic_note TEXT;\n"
            "UPDATE university SET synthetic_note = 'changed';\n"
            "DROP TABLE student;\n"
            "CREATE TABLE university (x INTEGER);\n",
            name="synthetic_bad_upgrade",
        )
        with self.assertRaisesRegex(MigrationError, "already exists"):
            apply_migrations(connection, [*load_migrations(), failing])
        self.assertEqual(schema_snapshot(connection), schema)
        self.assertEqual(rows(connection, "SELECT * FROM schema_migrations"), history)
        self.assertEqual(
            rows(connection, "SELECT university_id FROM university"), [(university_id,)]
        )
        self.assertEqual(pragma(connection, "user_version"), 6)
        self.assertEqual(pragma(connection, "foreign_keys"), 1)

    def test_foreign_key_violations_roll_the_migration_back(self) -> None:
        connection = self.open()
        apply_migrations(connection)
        orphan = synthetic_migration(
            7,
            "INSERT INTO course (university_id, subject_code, catalog_number) "
            "VALUES (999, 'SYN', '1');\n",
            name="synthetic_orphan",
        )
        with self.assertRaisesRegex(MigrationError, r"foreign key violation.*course"):
            apply_migrations(connection, [*load_migrations(), orphan])
        self.assertEqual(scalar(connection, "SELECT count(*) FROM course"), 0)
        self.assertEqual(pragma(connection, "user_version"), 6)
        self.assertEqual(pragma(connection, "foreign_keys"), 1)

    def test_check_constraint_violation_rolls_the_migration_back(self) -> None:
        connection = self.open()
        apply_migrations(connection)
        invalid = synthetic_migration(
            7,
            "INSERT INTO university (university_key, name) VALUES ('ok-key', 'Ok');\n"
            "INSERT INTO university (university_key, name) VALUES ('BAD KEY', "
            "'Bad');\n",
            name="synthetic_invalid_data",
        )
        with self.assertRaisesRegex(MigrationError, "CHECK constraint failed"):
            apply_migrations(connection, [*load_migrations(), invalid])
        self.assertEqual(scalar(connection, "SELECT count(*) FROM university"), 0)

    def test_foreign_keys_stay_off_after_failure_when_they_were_off(self) -> None:
        connection = self.open()
        connection.execute("PRAGMA foreign_keys = OFF")
        failing = synthetic_migration(1, "CREATE TABLE x (y);\nDROP TABLE missing;\n")
        with self.assertRaises(MigrationError):
            apply_migrations(connection, [failing])
        self.assertEqual(pragma(connection, "foreign_keys"), 0)


class MigrationSafetyTests(TemporaryDatabaseTestCase):
    def test_refuses_a_database_created_by_other_software(self) -> None:
        with closing(sqlite3.connect(self.path)) as other:
            other.execute("CREATE TABLE notes (body TEXT)")
            other.execute("INSERT INTO notes VALUES ('keep me')")
            other.commit()
        connection = self.open()
        with self.assertRaisesRegex(SchemaStateError, "refusing to touch it"):
            apply_migrations(connection)
        self.assertEqual(table_names(connection), {"notes"})
        self.assertEqual(rows(connection, "SELECT body FROM notes"), [("keep me",)])
        self.assertEqual(pragma(connection, "journal_mode"), "delete")
        with self.assertRaises(SchemaStateError):
            read_migration_status(connection)

    def test_refuses_a_database_with_another_application_id(self) -> None:
        connection = self.open()
        connection.execute("PRAGMA application_id = 1234")
        with self.assertRaisesRegex(SchemaStateError, "Not an Academic Advisor"):
            apply_migrations(connection)
        self.assertEqual(table_names(connection), set())

    def test_refuses_a_history_table_without_the_application_marker(self) -> None:
        connection = self.open()
        connection.execute("CREATE TABLE schema_migrations (version INTEGER)")
        with self.assertRaisesRegex(SchemaStateError, "not marked"):
            apply_migrations(connection)

    def test_detects_an_edited_applied_migration(self) -> None:
        connection = self.open()
        apply_migrations(connection)
        shipped = list(load_migrations())
        shipped[1] = dataclasses.replace(shipped[1], checksum="0" * 64)
        with self.assertRaisesRegex(SchemaStateError, "0002_student_records differs"):
            apply_migrations(connection, shipped)
        with self.assertRaisesRegex(SchemaStateError, "must never be edited"):
            read_migration_status(connection, shipped)

    def test_refuses_a_schema_newer_than_the_application(self) -> None:
        connection = self.open()
        apply_migrations(connection)
        older_application = load_migrations()[:2]
        with self.assertRaisesRegex(SchemaStateError, "newer than this application"):
            apply_migrations(connection, older_application)
        with self.assertRaisesRegex(SchemaStateError, "newer"):
            read_migration_status(connection, older_application)

    def test_requires_an_idle_autocommit_connection(self) -> None:
        with (
            closing(sqlite3.connect(":memory:")) as legacy,
            self.assertRaisesRegex(TransactionError, "autocommit=True"),
        ):
            apply_migrations(legacy)
        connection = self.open()
        connection.execute("BEGIN")
        with self.assertRaisesRegex(TransactionError, "transaction is open"):
            apply_migrations(connection)
        connection.execute("ROLLBACK")

    def test_waits_for_and_reports_a_concurrent_writer(self) -> None:
        connection = self.open()
        apply_migrations(connection, target_version=1)
        contender = self.open(busy_timeout=0.05)
        connection.execute("BEGIN IMMEDIATE")
        with self.assertRaisesRegex(MigrationError, "locked"):
            apply_migrations(contender)
        self.assertEqual(pragma(contender, "foreign_keys"), 1)
        connection.execute("ROLLBACK")
        self.assertEqual(apply_migrations(contender).current_version, 6)
        self.assertEqual(apply_migrations(connection).applied, ())


class MigrationStatusTests(TemporaryDatabaseTestCase):
    def test_status_of_an_empty_database_lists_everything_as_pending(self) -> None:
        connection = self.open()
        status = read_migration_status(connection)
        self.assertEqual(status.applied, ())
        self.assertEqual([m.version for m in status.pending], [1, 2, 3, 4, 5, 6])
        self.assertEqual((status.current_version, status.latest_version), (0, 6))
        self.assertFalse(status.is_current)
        self.assertEqual(schema_snapshot(connection), [], "status must not write")

    def test_status_after_a_partial_migration(self) -> None:
        connection = self.open()
        apply_migrations(connection, target_version=1)
        status = read_migration_status(connection)
        self.assertEqual(
            [a.label for a in status.applied], ["0001_catalog_and_provenance"]
        )
        self.assertEqual([m.version for m in status.pending], [2, 3, 4, 5, 6])
        self.assertRegex(status.applied[0].applied_at, r"^\d{4}-\d\d-\d\dT.*\.\d{3}Z$")

    def test_status_of_a_current_database(self) -> None:
        connection = self.open()
        apply_migrations(connection)
        status = read_migration_status(connection)
        self.assertTrue(status.is_current)
        self.assertEqual((status.current_version, status.latest_version), (6, 6))


if __name__ == "__main__":
    unittest.main()
