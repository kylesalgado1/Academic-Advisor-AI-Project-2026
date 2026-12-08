from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.dataset_tool import (
    TABLES,
    Dataset,
    DatasetError,
    atomic_write,
    build_rag,
    export_seed,
    load_dataset,
    main,
    sql_literal,
    validate_dataset,
)

ROOT = Path(__file__).resolve().parents[1]


class DatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = load_dataset(ROOT / "dataset.json")

    def setUp(self) -> None:
        self.dataset = copy.deepcopy(self.source)

    def assert_invalid(self, fragment: str) -> None:
        report = validate_dataset(self.dataset)
        self.assertFalse(report["valid"])
        self.assertTrue(any(fragment in error for error in report["errors"]), report["errors"])

    def test_real_dataset_consistent_and_partial(self) -> None:
        report = validate_dataset(self.dataset)
        self.assertTrue(report["valid"], report["errors"])
        self.assertEqual(report["programs_complete"], 0)
        self.assertEqual(report["cs_units"]["minimum"], 78)
        self.assertEqual(report["cs_units"]["maximum"], 81)

    def test_empty_dataset_invalid(self) -> None:
        report = validate_dataset(Dataset({}, {table: [] for table in TABLES}))
        self.assertFalse(report["valid"])

    def test_duplicate_id(self) -> None:
        self.dataset.tables["course"].append(copy.deepcopy(self.dataset.tables["course"][0]))
        self.assert_invalid("Duplicate course ID")

    def test_missing_foreign_key(self) -> None:
        self.dataset.tables["course_version"][0]["course_id"] = "missing"
        self.assert_invalid("Missing reference")

    def test_cross_catalog_reference(self) -> None:
        catalog = copy.deepcopy(self.dataset.tables["catalog_version"][0])
        catalog["catalog_version_id"] = "other-catalog"
        catalog["label"] = "2025-2026"
        self.dataset.tables["catalog_version"].append(catalog)
        self.dataset.tables["course_version"][0]["catalog_version_id"] = "other-catalog"
        self.assert_invalid("Cross-catalog reference")

    def test_false_completion_rejected(self) -> None:
        self.dataset.tables["program_version"][0]["requirements_fully_extracted"] = True
        self.assert_invalid("False completion claim")

    def test_course_units_reconcile_with_program_groups(self) -> None:
        row = next(r for r in self.dataset.tables["course_version"] if r["course_id"] == "csus:course:CSC-15")
        row.update(units_min=4, units_max=4)
        self.assert_invalid("Course-derived units differ")

    def test_cross_institution_assignment(self) -> None:
        self.dataset.tables["institution"].append({"institution_id":"other","name":"Other","official_url":"https://example.org/"})
        self.dataset.tables["course"][0]["institution_id"] = "other"
        self.assert_invalid("Cross-institution")

    def test_negative_units_rejected(self) -> None:
        self.dataset.tables["course_version"][0]["units_min"] = -1
        self.assert_invalid("Invalid units_min")

    def test_reversed_units_rejected(self) -> None:
        self.dataset.tables["course_version"][0].update(units_min=5, units_max=1)
        self.assert_invalid("Reversed interval")

    def test_missing_prerequisite_text(self) -> None:
        self.dataset.tables["course_version"][0].update(prerequisite_status="published", prerequisite_text=None)
        self.assert_invalid("Published prerequisite has no text")

    def test_missing_root(self) -> None:
        node = self.dataset.tables["rule_node"][0]
        node["parent_node_id"] = node["rule_node_id"]
        self.assert_invalid("exactly one root")

    def test_disconnected_rule_cycle(self) -> None:
        node = next(n for n in self.dataset.tables["rule_node"] if n["parent_node_id"])
        node["parent_node_id"] = node["rule_node_id"]
        self.assert_invalid("Disconnected or cyclic")

    def test_empty_boolean_group(self) -> None:
        node = next(n for n in self.dataset.tables["rule_node"] if n["operator"] == "condition")
        node["operator"] = "all"
        self.assert_invalid("Empty Boolean group")

    def test_threshold_requires_selector(self) -> None:
        node = next(n for n in self.dataset.tables["rule_node"] if n["operator"] == "course_count")
        node["predicate"] = {}
        self.assert_invalid("Threshold lacks options")

    def test_two_rule_owners_invalid(self) -> None:
        self.dataset.tables["rule_set"][0]["program_version_id"] = self.dataset.tables["program_version"][0]["program_version_id"]
        self.assert_invalid("exactly one owner")

    def test_prerequisite_concurrency_preserved(self) -> None:
        nodes = [n for n in self.dataset.tables["rule_node"] if n["rule_set_id"].endswith(":prereq-CSC-28")]
        concurrent = {n["title"] for n in nodes if n["timing"] == "before_or_concurrent"}
        self.assertEqual(concurrent, {"CSC 20", "MATH 30"})
        placement = [n for n in nodes if n["predicate"].get("exam") == "ALEKS PPL"]
        self.assertEqual(placement[0]["predicate"]["minimum_score"], 76)

    def test_concurrent_pair_not_strict_prerequisite_cycle(self) -> None:
        report = validate_dataset(self.dataset)
        self.assertEqual(report["potential_prerequisite_cycles"], [])
        self.assertTrue(any(any("MATH-29M" in node for node in group) for group in report["concurrent_cycles"]))

    def test_explicit_none_not_inferred(self) -> None:
        courses = self.dataset.tables["course_version"]
        self.assertTrue(any(c["prerequisite_status"] == "not_found" for c in courses))
        self.assertFalse(any(c["prerequisite_status"] == "explicit_none" for c in courses))

    def test_sql_quoting_and_json(self) -> None:
        self.assertEqual(sql_literal("O'Reilly\\n"), "'O''Reilly\\n'")
        self.assertEqual(sql_literal(None), "NULL")
        self.assertEqual(sql_literal(True), "TRUE")
        self.assertTrue(sql_literal({"operator":"any"}).endswith("::jsonb"))

    def test_sql_invalid_values(self) -> None:
        for value in (float("nan"), float("inf"), "nul\x00value", object()):
            with self.assertRaises(DatasetError):
                sql_literal(value)

    def test_export_repeatable(self) -> None:
        first = export_seed(self.dataset)
        self.assertEqual(first, export_seed(self.dataset))
        self.assertTrue(first.startswith("BEGIN;"))
        self.assertTrue(first.endswith("COMMIT;\n"))
        self.assertNotIn("DROP TABLE", first)
        self.assertIn("ON CONFLICT (course_id)", first)

    def test_rag_ids_and_required_fields(self) -> None:
        records = build_rag(self.dataset)
        ids = [r["chunk_id"] for r in records]
        self.assertEqual(len(ids), len(set(ids)))
        course_ids = set(self.dataset.index("course"))
        program_ids = set(self.dataset.index("program"))
        required = {"chunk_id","institution_id","catalog_version_id","program_ids","course_ids","content_type","title","text","source_url","source_section","retrieved_at","verification_status"}
        for record in records:
            self.assertLessEqual(required, set(record))
            self.assertLessEqual(set(record["course_ids"]), course_ids)
            self.assertLessEqual(set(record["program_ids"]), program_ids)

    def test_rag_carries_full_nested_conditions(self) -> None:
        records = build_rag(self.dataset)
        record = next(r for r in records if r["chunk_id"].endswith(":rule:prereq-ENGR-17:rag:v1"))
        root = record["rule_tree"]
        self.assertEqual(root["operator"], "any")
        self.assertEqual(len(root["children"]), 2)
        for branch in root["children"]:
            self.assertEqual(branch["operator"], "all")
            self.assertEqual(sum(n.get("timing") == "before_or_concurrent" for n in branch["children"]), 1)

    def test_invalid_json_and_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.json"
            with self.assertRaises(DatasetError):
                load_dataset(path)
            for content in ("", "[]", "{broken", json.dumps({"metadata":{},"tables":[]})):
                path.write_text(content)
                with self.assertRaises(DatasetError):
                    load_dataset(path)

    def test_atomic_write_failure_preserves_previous_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.txt"
            path.write_text("existing")
            with patch("tools.dataset_tool.os.replace", side_effect=OSError("failure")):
                with self.assertRaises(OSError):
                    atomic_write(path, "replacement")
            self.assertEqual(path.read_text(), "existing")
            self.assertEqual(len(list(Path(tmp).iterdir())), 1)

    def test_cli_missing_input_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(main(["validate","--dataset",str(Path(tmp)/"missing.json")]), 2)


if __name__ == "__main__":
    unittest.main()
