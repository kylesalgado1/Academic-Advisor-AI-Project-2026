import contextlib
import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from academic_advisor.persistence import apply_migrations, connect
from academic_advisor.persistence.__main__ import main


class PersistenceCommandLineTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.database = self.directory / "data" / "advisor.sqlite3"

        environment = mock.patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)

        working_directory = contextlib.chdir(self.directory)
        working_directory.__enter__()
        self.addCleanup(working_directory.__exit__, None, None, None)

    def run_main(self, *argv: str) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            exit_code = main(list(argv))
        return exit_code, stdout.getvalue(), stderr.getvalue()

    def test_migrate_creates_the_database_and_is_repeatable(self) -> None:
        code, out, err = self.run_main("--database", str(self.database), "migrate")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Applied 6 migration(s)", out)
        self.assertIn("0001_catalog_and_provenance", out)
        self.assertTrue(self.database.is_file())

        code, out, err = self.run_main("--database", str(self.database), "migrate")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("is up to date (schema version 6)", out)

    def test_status_reports_current_and_pending_versions(self) -> None:
        with closing(connect(self.database, create=True)) as connection:
            apply_migrations(connection, target_version=1)
        code, out, _ = self.run_main("--database", str(self.database), "status")
        self.assertEqual(code, 1)
        self.assertIn("Schema version 1 of 6 (5 pending)", out)
        self.assertIn("applied  0001_catalog_and_provenance", out)
        self.assertIn("pending  0003_audit_snapshots", out)
        self.assertIn("pending  0004_source_fetch_log", out)
        self.assertIn("pending  0005_catalog_publication", out)

        self.run_main("--database", str(self.database), "migrate")
        code, out, _ = self.run_main("--database", str(self.database), "status")
        self.assertEqual(code, 0)
        self.assertIn("Schema version 6 of 6 (up to date)", out)

    def test_status_never_creates_a_database(self) -> None:
        code, out, err = self.run_main("--database", str(self.database), "status")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("No database at", err)
        self.assertFalse(self.database.exists())

    def test_migrate_refuses_a_foreign_database(self) -> None:
        foreign = self.directory / "other.sqlite3"
        with closing(sqlite3.connect(foreign)) as other:
            other.execute("CREATE TABLE notes (body TEXT)")
            other.commit()
        code, out, err = self.run_main("--database", str(foreign), "migrate")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("Migration failed: ", err)
        self.assertIn("refusing to touch it", err)

    def test_database_path_defaults_to_the_configured_setting(self) -> None:
        os.environ["ADVISOR_DATABASE_PATH"] = "from-environment.sqlite3"
        code, out, _ = self.run_main("migrate")
        self.assertEqual(code, 0)
        self.assertTrue((self.directory / "from-environment.sqlite3").is_file())
        self.assertIn(str(self.directory / "from-environment.sqlite3"), out)

    def test_database_path_is_read_from_dotenv_files(self) -> None:
        (self.directory / ".env").write_text(
            "ADVISOR_DATABASE_PATH=from-dotenv.sqlite3\n"
        )
        self.assertEqual(self.run_main("migrate")[0], 0)
        self.assertTrue((self.directory / "from-dotenv.sqlite3").is_file())

        custom = self.directory / "custom.env"
        custom.write_text("ADVISOR_DATABASE_PATH=from-custom.sqlite3\n")
        self.assertEqual(self.run_main("--env-file", str(custom), "migrate")[0], 0)
        self.assertTrue((self.directory / "from-custom.sqlite3").is_file())

    def test_default_path_is_under_the_working_directory(self) -> None:
        self.assertEqual(self.run_main("migrate")[0], 0)
        self.assertTrue(
            (self.directory / "data" / "academic_advisor.sqlite3").is_file()
        )

    def test_configuration_errors_exit_with_status_2(self) -> None:
        os.environ["ADVISOR_DATABASE_PATH"] = ":memory:"
        code, _, err = self.run_main("migrate")
        self.assertEqual(code, 2)
        self.assertIn("Configuration error: ADVISOR_DATABASE_PATH", err)
        code, _, err = self.run_main("--env-file", "missing.env", "status")
        self.assertEqual(code, 2)
        self.assertIn("not found", err)

    def test_a_command_is_required(self) -> None:
        with (
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit) as raised,
        ):
            main([])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("COMMAND", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
