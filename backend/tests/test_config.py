import codecs
import dataclasses
import tempfile
import unittest
from pathlib import Path

from academic_advisor.config import (
    DEFAULT_CORS_ORIGINS,
    DEFAULT_DATABASE_PATH,
    SETTING_ENV_VARS,
    Settings,
    SettingsError,
    load_settings,
    read_env_file,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]


class LoadSettingsTests(unittest.TestCase):
    def test_defaults_when_environment_is_empty(self) -> None:
        self.assertEqual(
            load_settings({}),
            Settings(host="127.0.0.1", port=8000, log_level="info"),
        )

    def test_reads_trims_and_normalizes_overrides(self) -> None:
        settings = load_settings(
            {
                "ADVISOR_HOST": " localhost ",
                "ADVISOR_PORT": " 8123 ",
                "ADVISOR_LOG_LEVEL": "DEBUG",
            }
        )
        self.assertEqual(
            settings, Settings(host="localhost", port=8123, log_level="debug")
        )

    def test_accepts_ip_addresses_and_hostnames(self) -> None:
        for host in ("127.0.0.1", "::1", "192.168.1.20", "api.local", "localhost"):
            with self.subTest(host=host):
                self.assertEqual(load_settings({"ADVISOR_HOST": host}).host, host)

    def test_rejects_hosts_that_are_not_bare_addresses(self) -> None:
        invalid = (
            "http://localhost",
            "localhost:8000",
            "local host",
            "bad_host",
            "-leading-hyphen",
            "trailing.dot.",
            "a" * 64,
        )
        for host in invalid:
            with (
                self.subTest(host=host),
                self.assertRaisesRegex(SettingsError, "ADVISOR_HOST"),
            ):
                load_settings({"ADVISOR_HOST": host})

    def test_accepts_port_boundaries(self) -> None:
        self.assertEqual(load_settings({"ADVISOR_PORT": "1"}).port, 1)
        self.assertEqual(load_settings({"ADVISOR_PORT": "65535"}).port, 65535)

    def test_rejects_invalid_ports(self) -> None:
        # str.isdigit() accepts full-width digits; ports must be ASCII.
        fullwidth_8000 = "".join(chr(0xFF10 + int(digit)) for digit in "8000")
        for port in ("0", "65536", "-1", "+80", "80.5", "eighty", fullwidth_8000):
            with (
                self.subTest(port=port),
                self.assertRaisesRegex(SettingsError, "ADVISOR_PORT"),
            ):
                load_settings({"ADVISOR_PORT": port})

    def test_rejects_set_but_empty_values(self) -> None:
        for name in SETTING_ENV_VARS:
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(SettingsError, f"{name} is set but empty"),
            ):
                load_settings({name: "   "})

    def test_rejects_unknown_log_level(self) -> None:
        with self.assertRaisesRegex(SettingsError, "ADVISOR_LOG_LEVEL"):
            load_settings({"ADVISOR_LOG_LEVEL": "verbose"})

    def test_database_path_defaults_to_a_relative_data_file(self) -> None:
        self.assertEqual(
            load_settings({}).database_path, Path("data") / "academic_advisor.sqlite3"
        )
        self.assertEqual(Settings().database_path, DEFAULT_DATABASE_PATH)
        self.assertFalse(DEFAULT_DATABASE_PATH.is_absolute())

    def test_database_path_override_is_trimmed(self) -> None:
        settings = load_settings({"ADVISOR_DATABASE_PATH": " /srv/advisor/db.sqlite3 "})
        self.assertEqual(settings.database_path, Path("/srv/advisor/db.sqlite3"))
        self.assertEqual(
            load_settings({"ADVISOR_DATABASE_PATH": "~/advisor.sqlite3"}).database_path,
            Path("~/advisor.sqlite3"),
        )

    def test_rejects_database_paths_that_are_not_plain_files(self) -> None:
        line_break = "two" + chr(10) + "lines.sqlite3"
        nul = "bad" + chr(0) + ".sqlite3"
        for value in (
            ":memory:",
            "file:advisor.sqlite3?mode=ro",
            "FILE:advisor.sqlite3",
            "data/",
            "data\\",
            line_break,
            nul,
        ):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(SettingsError, "ADVISOR_DATABASE_PATH"),
            ):
                load_settings({"ADVISOR_DATABASE_PATH": value})

    def test_ignores_unrelated_variables(self) -> None:
        self.assertEqual(
            load_settings({"PATH": "/usr/bin", "ADVISOR_UNKNOWN": "x"}), Settings()
        )

    def test_settings_are_immutable(self) -> None:
        settings = Settings()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            settings.port = 9000  # type: ignore[misc]


class CorsOriginTests(unittest.TestCase):
    """Only loopback frontend origins may call the API cross-origin."""

    def origins(self, value: str) -> tuple[str, ...]:
        return load_settings({"ADVISOR_CORS_ORIGINS": value}).cors_origins

    def test_defaults_are_the_frontend_dev_and_preview_servers(self) -> None:
        self.assertEqual(load_settings({}).cors_origins, DEFAULT_CORS_ORIGINS)
        self.assertEqual(
            DEFAULT_CORS_ORIGINS,
            (
                "http://127.0.0.1:5173",
                "http://localhost:5173",
                "http://127.0.0.1:4173",
                "http://localhost:4173",
            ),
        )

    def test_accepts_loopback_origins_and_normalizes_them(self) -> None:
        self.assertEqual(
            self.origins(
                " HTTP://LOCALHOST:3000 , https://127.0.0.1,http://[::1]:5173"
            ),
            ("http://localhost:3000", "https://127.0.0.1", "http://[::1]:5173"),
        )

    def test_none_disables_cross_origin_access(self) -> None:
        self.assertEqual(self.origins("none"), ())
        self.assertEqual(self.origins("NONE"), ())

    def test_rejects_anything_but_loopback_origins(self) -> None:
        for value in (
            "*",
            "https://evil.example",
            "http://192.168.1.20:5173",
            "http://localhost.evil.example:5173",
            "http://127.0.0.1:5173/",
            "http://127.0.0.1:5173/app",
            "http://user@127.0.0.1:5173",
            "ftp://127.0.0.1",
            "127.0.0.1:5173",
            "http://127.0.0.1:0",
            "http://127.0.0.1:65536",
            "http://127.0.0.1:5173,",
            "http://127.0.0.1:5173,none",
        ):
            with self.subTest(value=value), self.assertRaises(SettingsError):
                self.origins(value)

    def test_rejects_duplicates_and_long_lists(self) -> None:
        with self.assertRaisesRegex(SettingsError, "twice"):
            self.origins("http://localhost:5173,http://LOCALHOST:5173")
        many = ",".join(f"http://localhost:{port}" for port in range(5000, 5017))
        with self.assertRaisesRegex(SettingsError, "at most 16"):
            self.origins(many)


class OllamaSettingsTests(unittest.TestCase):
    def test_defaults_are_the_documented_local_ollama_values(self) -> None:
        settings = load_settings({})
        self.assertEqual(settings.ollama_base_url, "http://127.0.0.1:11434")
        self.assertEqual(settings.ollama_embed_model, "embeddinggemma")
        self.assertEqual(settings.ollama_embed_timeout_seconds, 20.0)
        self.assertEqual(settings.retrieval_embeddings, "auto")
        self.assertEqual(settings.ollama_chat_model, "qwen3:8b")
        self.assertEqual(settings.ollama_chat_timeout_seconds, 60.0)
        self.assertEqual(settings.explanations, "auto")
        self.assertEqual(settings.explanation_passages, 4)
        self.assertEqual(settings.explanation_context_characters, 6000)

    def test_chat_model_timeout_and_retrieval_budget_overrides(self) -> None:
        settings = load_settings(
            {
                "OLLAMA_CHAT_MODEL": "qwen3:4b",
                "OLLAMA_CHAT_TIMEOUT_SECONDS": "600",
                "ADVISOR_EXPLANATIONS": "Off",
                "ADVISOR_EXPLANATION_PASSAGES": "0",
                "ADVISOR_EXPLANATION_CONTEXT_CHARACTERS": "40000",
            }
        )
        self.assertEqual(settings.ollama_chat_model, "qwen3:4b")
        self.assertEqual(settings.ollama_chat_timeout_seconds, 600.0)
        self.assertEqual(settings.explanations, "off")
        self.assertEqual(settings.explanation_passages, 0)
        self.assertEqual(settings.explanation_context_characters, 40000)
        bounds = load_settings(
            {
                "ADVISOR_EXPLANATION_PASSAGES": "10",
                "ADVISOR_EXPLANATION_CONTEXT_CHARACTERS": "500",
            }
        )
        self.assertEqual(bounds.explanation_passages, 10)
        self.assertEqual(bounds.explanation_context_characters, 500)

    def test_accepts_loopback_addresses_models_and_bounded_timeouts(self) -> None:
        settings = load_settings(
            {
                "OLLAMA_BASE_URL": "HTTP://LOCALHOST:11500/",
                "OLLAMA_EMBED_MODEL": "library/embeddinggemma:300m",
                "OLLAMA_EMBED_TIMEOUT_SECONDS": "0.5",
                "ADVISOR_RETRIEVAL_EMBEDDINGS": "OFF",
            }
        )
        self.assertEqual(settings.ollama_base_url, "http://localhost:11500")
        self.assertEqual(settings.ollama_embed_model, "library/embeddinggemma:300m")
        self.assertEqual(settings.ollama_embed_timeout_seconds, 0.5)
        self.assertEqual(settings.retrieval_embeddings, "off")
        for url in ("http://127.0.0.2:1", "https://[::1]", "http://127.0.0.1"):
            with self.subTest(url=url):
                load_settings({"OLLAMA_BASE_URL": url})

    def test_rejects_hosted_or_malformed_values(self) -> None:
        cases = {
            "OLLAMA_BASE_URL": (
                "https://api.example.com",
                "http://10.0.0.5:11434",
                "http://127.0.0.1:11434/api",
                "http://127.0.0.1:0",
                "ftp://127.0.0.1",
                "http://user@127.0.0.1",
            ),
            "OLLAMA_EMBED_MODEL": ("bad name", "-x", "x" * 201, "a:b:c"),
            "OLLAMA_EMBED_TIMEOUT_SECONDS": ("0", "0.4", "601", "nan", "soon"),
            "ADVISOR_RETRIEVAL_EMBEDDINGS": ("on", "yes"),
            "OLLAMA_CHAT_MODEL": ("qwen3 8b", "https://hosted/model", "x" * 201),
            "OLLAMA_CHAT_TIMEOUT_SECONDS": ("0", "601", "inf", "later"),
            "ADVISOR_EXPLANATIONS": ("on", "cloud"),
            "ADVISOR_EXPLANATION_PASSAGES": ("-1", "11", "2.5", "four", "\uff14"),
            "ADVISOR_EXPLANATION_CONTEXT_CHARACTERS": ("499", "40001", "1e4"),
        }
        for name, values in cases.items():
            for value in values:
                with (
                    self.subTest(name=name, value=value),
                    self.assertRaises(SettingsError),
                ):
                    load_settings({name: value})


class AllowedHostTests(unittest.TestCase):
    """Host headers the API answers (protection against DNS rebinding)."""

    def test_loopback_names_by_default(self) -> None:
        self.assertEqual(Settings().allowed_hosts, ("127.0.0.1", "localhost", "[::1]"))

    def test_a_specific_bind_address_is_added(self) -> None:
        self.assertEqual(
            Settings(host="192.0.2.10").allowed_hosts,
            ("127.0.0.1", "localhost", "[::1]", "192.0.2.10"),
        )
        self.assertEqual(
            Settings(host="2001:db8::1").allowed_hosts[-1], "[2001:db8::1]"
        )
        self.assertEqual(Settings(host="API.Local").allowed_hosts[-1], "api.local")
        self.assertEqual(Settings(host="::1").allowed_hosts, Settings().allowed_hosts)

    def test_an_unspecified_bind_address_adds_nothing(self) -> None:
        for host in ("0.0.0.0", "::"):  # noqa: S104 - checking the refusal
            with self.subTest(host=host):
                self.assertEqual(
                    Settings(host=host).allowed_hosts,
                    ("127.0.0.1", "localhost", "[::1]"),
                )


class ReadEnvFileTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def _write(self, content: str | bytes) -> Path:
        path = self.directory / ".env"
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def test_parses_comments_blank_lines_export_prefix_and_quotes(self) -> None:
        path = self._write(
            "# comment\n"
            "\n"
            "ADVISOR_HOST=localhost\n"
            "export ADVISOR_PORT = 9000\n"
            "  # indented comment\n"
            'DOUBLE="two words"\n'
            "SINGLE='x'\n"
            "MISMATCHED=\"x'\n"
        )
        self.assertEqual(
            read_env_file(path),
            {
                "ADVISOR_HOST": "localhost",
                "ADVISOR_PORT": "9000",
                "DOUBLE": "two words",
                "SINGLE": "x",
                "MISMATCHED": "\"x'",
            },
        )

    def test_empty_file_yields_no_values(self) -> None:
        self.assertEqual(read_env_file(self._write("")), {})

    def test_value_keeps_additional_equals_signs(self) -> None:
        self.assertEqual(read_env_file(self._write("A=b=c\n")), {"A": "b=c"})

    def test_empty_value_is_preserved_for_validation(self) -> None:
        values = read_env_file(self._write("ADVISOR_PORT=\n"))
        self.assertEqual(values, {"ADVISOR_PORT": ""})
        with self.assertRaisesRegex(SettingsError, "set but empty"):
            load_settings(values)

    def test_utf8_byte_order_mark_is_ignored(self) -> None:
        path = self._write(codecs.BOM_UTF8 + b"ADVISOR_PORT=8001\n")
        self.assertEqual(read_env_file(path), {"ADVISOR_PORT": "8001"})

    def test_rejects_malformed_lines_with_line_number(self) -> None:
        for content in ("OK=1\nno separator\n", "OK=1\n1BAD=x\n", "OK=1\n=x\n"):
            with (
                self.subTest(content=content),
                self.assertRaisesRegex(SettingsError, r"\.env:2: expected KEY=VALUE"),
            ):
                read_env_file(self._write(content))

    def test_malformed_line_contents_are_not_echoed(self) -> None:
        with self.assertRaises(SettingsError) as raised:
            read_env_file(self._write("token value that must stay private\n"))
        self.assertNotIn("private", str(raised.exception))

    def test_rejects_duplicate_keys(self) -> None:
        with self.assertRaisesRegex(SettingsError, r":2: duplicate key A\."):
            read_env_file(self._write("A=1\nA=2\n"))

    def test_missing_file_raises_settings_error(self) -> None:
        with self.assertRaisesRegex(SettingsError, "not found"):
            read_env_file(self.directory / "absent.env")

    def test_directory_path_raises_settings_error(self) -> None:
        with self.assertRaisesRegex(SettingsError, "Cannot read"):
            read_env_file(self.directory)

    def test_non_utf8_content_raises_settings_error(self) -> None:
        with self.assertRaisesRegex(SettingsError, "Cannot read"):
            read_env_file(self._write(b"ADVISOR_HOST=\xff\xfe\n"))


class EnvExampleTests(unittest.TestCase):
    """``backend/.env.example`` must stay valid and document every setting."""

    def test_example_documents_exactly_the_supported_settings(self) -> None:
        values = read_env_file(BACKEND_DIR / ".env.example")
        self.assertEqual(set(values), set(SETTING_ENV_VARS))

    def test_example_values_match_the_defaults(self) -> None:
        values = read_env_file(BACKEND_DIR / ".env.example")
        self.assertEqual(load_settings(values), Settings())


if __name__ == "__main__":
    unittest.main()
