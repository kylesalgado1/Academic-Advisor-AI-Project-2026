import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from uvicorn.config import LOGGING_CONFIG

from academic_advisor.__main__ import APP_FACTORY, PACKAGE_DIR, log_config, main
from academic_advisor.config import LogLevel


class LauncherTests(unittest.TestCase):
    """The launcher resolves configuration and hands off to Uvicorn.

    ``uvicorn.run`` is mocked, so no server is started and no port is bound.
    """

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

        environment = mock.patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)

        working_directory = contextlib.chdir(self.directory)
        working_directory.__enter__()
        self.addCleanup(working_directory.__exit__, None, None, None)

        uvicorn_run = mock.patch("academic_advisor.__main__.uvicorn.run")
        self.uvicorn_run = uvicorn_run.start()
        self.addCleanup(uvicorn_run.stop)

    def _main(self, *argv: str) -> tuple[int, str]:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            exit_code = main(list(argv))
        return exit_code, stderr.getvalue()

    def test_starts_factory_with_default_settings(self) -> None:
        exit_code, stderr = self._main()
        self.assertEqual((exit_code, stderr), (0, ""))
        self.uvicorn_run.assert_called_once_with(
            APP_FACTORY,
            factory=True,
            host="127.0.0.1",
            port=8000,
            log_level="info",
            log_config=log_config("info"),
            reload=False,
            reload_dirs=None,
        )

    def test_application_log_lines_use_uvicorn_handler_and_level(self) -> None:
        cases: tuple[tuple[LogLevel, int], ...] = (
            ("info", 20),
            ("warning", 30),
            ("trace", 5),
        )
        for level, number in cases:
            with self.subTest(level=level):
                config = log_config(level)
                self.assertEqual(
                    config["loggers"]["academic_advisor"],
                    {"handlers": ["default"], "level": number, "propagate": False},
                )
                self.assertIn("default", config["handlers"])
                self.assertIn("uvicorn.error", config["loggers"])
        # Uvicorn's own default configuration is copied, never changed.
        self.assertNotIn("academic_advisor", LOGGING_CONFIG["loggers"])
        os.environ["ADVISOR_LOG_LEVEL"] = "debug"
        exit_code, _ = self._main()
        self.assertEqual(exit_code, 0)
        passed = self.uvicorn_run.call_args.kwargs["log_config"]
        self.assertEqual(passed["loggers"]["academic_advisor"]["level"], 10)

    def test_factory_reference_resolves_to_the_app_factory(self) -> None:
        from academic_advisor.api.app import create_app

        self.assertEqual(APP_FACTORY, f"{create_app.__module__}:create_app")

    def test_reload_watches_only_the_package_sources(self) -> None:
        exit_code, _ = self._main("--reload")
        self.assertEqual(exit_code, 0)
        kwargs = self.uvicorn_run.call_args.kwargs
        self.assertIs(kwargs["reload"], True)
        self.assertEqual(kwargs["reload_dirs"], [str(PACKAGE_DIR)])
        self.assertTrue((PACKAGE_DIR / "__main__.py").is_file())

    def test_reads_dotenv_from_working_directory(self) -> None:
        (self.directory / ".env").write_text("ADVISOR_PORT=9001\n", encoding="utf-8")
        exit_code, _ = self._main()
        self.assertEqual(exit_code, 0)
        self.assertEqual(self.uvicorn_run.call_args.kwargs["port"], 9001)
        self.assertEqual(os.environ["ADVISOR_PORT"], "9001")

    def test_process_environment_overrides_dotenv(self) -> None:
        (self.directory / ".env").write_text("ADVISOR_PORT=9001\n", encoding="utf-8")
        os.environ["ADVISOR_PORT"] = "9002"
        exit_code, _ = self._main()
        self.assertEqual(exit_code, 0)
        self.assertEqual(self.uvicorn_run.call_args.kwargs["port"], 9002)

    def test_explicit_env_file_is_used_instead_of_dotenv(self) -> None:
        (self.directory / ".env").write_text("ADVISOR_PORT=9001\n", encoding="utf-8")
        custom = self.directory / "custom.env"
        custom.write_text("ADVISOR_LOG_LEVEL=warning\n", encoding="utf-8")
        exit_code, _ = self._main("--env-file", str(custom))
        self.assertEqual(exit_code, 0)
        kwargs = self.uvicorn_run.call_args.kwargs
        self.assertEqual((kwargs["port"], kwargs["log_level"]), (8000, "warning"))

    def test_missing_explicit_env_file_is_a_configuration_error(self) -> None:
        exit_code, stderr = self._main("--env-file", "missing.env")
        self.assertEqual(exit_code, 2)
        self.assertIn("Configuration error: Environment file not found", stderr)
        self.uvicorn_run.assert_not_called()

    def test_invalid_setting_is_a_configuration_error(self) -> None:
        os.environ["ADVISOR_PORT"] = "not-a-port"
        exit_code, stderr = self._main()
        self.assertEqual(exit_code, 2)
        self.assertIn("ADVISOR_PORT", stderr)
        self.uvicorn_run.assert_not_called()

    def test_malformed_dotenv_is_a_configuration_error(self) -> None:
        (self.directory / ".env").write_text("not valid\n", encoding="utf-8")
        exit_code, stderr = self._main()
        self.assertEqual(exit_code, 2)
        self.assertIn(".env:1:", stderr)
        self.uvicorn_run.assert_not_called()

    def test_unknown_argument_exits_with_usage_error(self) -> None:
        with (
            contextlib.redirect_stderr(io.StringIO()) as stderr,
            self.assertRaises(SystemExit) as raised,
        ):
            main(["--port", "1"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("unrecognized arguments", stderr.getvalue())
        self.uvicorn_run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
