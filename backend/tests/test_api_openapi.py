"""The API contract as documented by OpenAPI, and static rules for the api package."""

import ast
import importlib
import inspect
import pkgutil
import re
import unittest
from pathlib import Path
from typing import Any, Final

from fastapi.testclient import TestClient
from pydantic_core import PydanticUndefined

import academic_advisor.api.schemas as schemas_package
from academic_advisor.api.app import create_app
from academic_advisor.api.schemas.base import ResponseModel
from academic_advisor.config import Settings
from tests.api_fixtures import BASE_URL

API_DIR: Final = Path(schemas_package.__file__).resolve().parents[1]
ERROR_REF: Final = "#/components/schemas/ErrorResponse"
#: Response fields that may have a default: they are filled explicitly, or
#: hold a constant the read model has no attribute for.
DEFAULTS_ALLOWED: Final = frozenset(
    {
        ("CourseRequisiteModel", "kind"),
        *(
            ("ErrorResponse", name)
            for name in (
                "field",
                "errors",
                "entity",
                "existing_id",
                "expected_progress_version",
                "current_progress_version",
                "missing_questions",
                "required_consent",
                "rejection_code",
                "plan_issues",
                "decision",
                "status_changes",
                "retryable",
            )
        ),
    }
)
#: SQL statement shapes (this codebase writes SQL keywords in upper case).
SQL: Final = re.compile(
    r"SELECT\s.+\sFROM\s|INSERT\s+INTO\s|UPDATE\s+\w+\s+SET\s|DELETE\s+FROM\s"
    r"|PRAGMA\s+\w+|CREATE\s+(TABLE|TRIGGER|INDEX)\s"
)
FORBIDDEN_IMPORTS: Final = (
    "academic_advisor.persistence",
    "academic_advisor.eligibility",
    "academic_advisor.audit",
    "academic_advisor.roadmap",
    "academic_advisor.catalog",
    "sqlite3",
)


def openapi() -> dict[str, Any]:
    client = TestClient(create_app(Settings()), base_url=BASE_URL)
    schema: dict[str, Any] = client.get("/openapi.json").json()
    return schema


def operations(schema: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (path, method, operation)
        for path, methods in schema["paths"].items()
        for method, operation in methods.items()
    ]


class OpenApiTests(unittest.TestCase):
    schema: dict[str, Any]

    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = openapi()

    def test_every_path_is_versioned(self) -> None:
        unversioned = [p for p in self.schema["paths"] if not p.startswith("/api/v1/")]
        self.assertEqual(unversioned, ["/"])

    def test_every_operation_has_a_typed_success_response(self) -> None:
        for path, method, operation in operations(self.schema):
            with self.subTest(path=path, method=method):
                success = [
                    code for code in operation["responses"] if code in {"200", "201"}
                ]
                self.assertEqual(len(success), 1)
                content = operation["responses"][success[0]]["content"]
                reference = content["application/json"]["schema"]["$ref"]
                self.assertTrue(reference.startswith("#/components/schemas/"))
                self.assertTrue(operation.get("summary"))

    def test_data_operations_document_their_errors(self) -> None:
        for path, method, operation in operations(self.schema):
            if path in {
                "/",
                "/api/v1/health",
                "/api/v1/health/ready",
                "/api/v1/health/assistant",
            }:
                continue
            with self.subTest(path=path, method=method):
                responses = operation["responses"]
                self.assertEqual(
                    responses["503"]["content"]["application/json"]["schema"]["$ref"],
                    ERROR_REF,
                )
                if "requestBody" in operation:
                    for status in ("400", "415", "422"):
                        reference = responses[status]["content"]["application/json"]
                        self.assertEqual(reference["schema"]["$ref"], ERROR_REF)
                if "{" in path:
                    self.assertIn("404", responses)

    def test_operation_ids_are_unique(self) -> None:
        ids = [operation["operationId"] for _, _, operation in operations(self.schema)]
        self.assertEqual(len(ids), len(set(ids)))

    def test_statuses_are_documented_with_their_text_labels(self) -> None:
        components = self.schema["components"]["schemas"]
        self.assertEqual(
            components["DisplayStatus"]["enum"],
            ["counts", "not_applicable", "available", "locked", "needs_review"],
        )
        node = components["CourseNodeModel"]
        self.assertLessEqual({"status", "label", "color"}, set(node["required"]))
        self.assertIs(node["additionalProperties"], False)

    def test_the_expected_operations_exist(self) -> None:
        expected = {
            ("get", "/api/v1/universities"),
            ("get", "/api/v1/catalogs/{catalog_edition_id}/programs"),
            ("get", "/api/v1/programs/{program_edition_id}"),
            ("get", "/api/v1/catalogs/{catalog_edition_id}/courses/{course_id}"),
            (
                "get",
                "/api/v1/catalogs/{catalog_edition_id}/courses/{course_id}/prerequisites",
            ),
            ("get", "/api/v1/citations/{source_citation_id}"),
            ("post", "/api/v1/students"),
            (
                "put",
                "/api/v1/students/{student_id}/onboarding/starting-points/{subject}",
            ),
            ("get", "/api/v1/students/{student_id}/roadmap"),
            ("get", "/api/v1/students/{student_id}/audit"),
            ("get", "/api/v1/students/{student_id}/plan/minor-options"),
            ("post", "/api/v1/students/{student_id}/plan/changes/preview"),
            ("post", "/api/v1/students/{student_id}/plan/changes/confirm"),
            ("post", "/api/v1/students/{student_id}/course-commands/preview"),
            ("post", "/api/v1/students/{student_id}/course-commands/confirm"),
            ("post", "/api/v1/students/{student_id}/course-commands/cancel"),
            ("get", "/api/v1/health/ready"),
            ("get", "/api/v1/health/assistant"),
        }
        documented = {(method, path) for path, method, _ in operations(self.schema)}
        self.assertLessEqual(expected, documented)


class SchemaRuleTests(unittest.TestCase):
    def response_models(self) -> list[type[ResponseModel]]:
        found: list[type[ResponseModel]] = []
        for info in pkgutil.iter_modules(schemas_package.__path__):
            module = importlib.import_module(f"{schemas_package.__name__}.{info.name}")
            for _, value in inspect.getmembers(module, inspect.isclass):
                if (
                    issubclass(value, ResponseModel)
                    and value.__module__ == module.__name__
                ):
                    found.append(value)
        errors = importlib.import_module("academic_advisor.api.errors")
        found.extend(
            value
            for _, value in inspect.getmembers(errors, inspect.isclass)
            if issubclass(value, ResponseModel) and value.__module__ == errors.__name__
        )
        return found

    def test_response_fields_have_no_silent_defaults(self) -> None:
        models = self.response_models()
        self.assertGreater(len(models), 80)
        defaults = {
            (model.__name__, name)
            for model in models
            for name, field in model.model_fields.items()
            if field.default is not PydanticUndefined or field.default_factory
        }
        self.assertEqual(defaults - DEFAULTS_ALLOWED, set())


class RouteRuleTests(unittest.TestCase):
    """Handlers validate input and call services: no SQL, no engines."""

    def modules(self) -> list[tuple[str, ast.Module]]:
        return [
            (path.name, ast.parse(path.read_text(encoding="utf-8")))
            for path in sorted((API_DIR / "routes").glob("*.py"))
        ] + [
            (path.name, ast.parse(path.read_text(encoding="utf-8")))
            for path in (
                API_DIR / "app.py",
                API_DIR / "health.py",
                API_DIR / "errors.py",
            )
        ]

    def test_no_sql_in_the_api(self) -> None:
        for name, tree in self.modules():
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    with self.subTest(module=name, text=node.value[:40]):
                        self.assertIsNone(SQL.search(node.value))

    def test_the_sql_check_recognizes_sql(self) -> None:
        self.assertIsNotNone(SQL.search("SELECT student_id FROM student WHERE x = ?"))
        self.assertIsNotNone(SQL.search("UPDATE student SET display_name = ?"))
        self.assertIsNone(SQL.search("Select or switch the major (from settings)"))

    def test_routes_reach_no_engine_or_database_directly(self) -> None:
        for path in sorted(API_DIR.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                for name in names:
                    with self.subTest(module=path.name, imported=name):
                        self.assertFalse(name.startswith(FORBIDDEN_IMPORTS))


if __name__ == "__main__":
    unittest.main()
