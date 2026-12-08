from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

type Row = dict[str, Any]
type JsonObject = dict[str, Any]

TABLES: tuple[str, ...] = (
    "institution", "campus", "catalog_version", "degree_type",
    "source_document", "citation", "program", "program_version",
    "program_variant", "course", "course_version", "policy", "rule_set",
    "rule_node", "course_reference", "course_relationship", "ge_category",
    "ge_course_approval", "program_ge_rule", "overlap_policy", "extraction_issue",
)
FOREIGN_KEYS: Mapping[str, str] = {
    "institution_id": "institution", "campus_id": "campus",
    "catalog_version_id": "catalog_version", "degree_type_id": "degree_type",
    "source_document_id": "source_document", "citation_id": "citation",
    "program_id": "program", "program_version_id": "program_version",
    "course_id": "course", "course_version_id": "course_version",
    "from_course_version_id": "course_version",
    "to_course_version_id": "course_version",
    "related_course_version_id": "course_version", "policy_id": "policy",
    "rule_set_id": "rule_set", "parent_node_id": "rule_node",
    "ge_category_id": "ge_category",
}
OPERATORS = frozenset({"all", "any", "course", "credits", "course_count", "condition", "unresolved"})


class DatasetError(ValueError):
    pass


@dataclass(frozen=True)
class Dataset:
    metadata: JsonObject
    tables: dict[str, list[Row]]

    def index(self, table: str) -> dict[str, Row]:
        return {row[f"{table}_id"]: row for row in self.tables[table]}


def load_dataset(path: Path) -> Dataset:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise DatasetError(f"Cannot read dataset: {exc}") from exc
    if not isinstance(raw, dict) or set(raw) != {"metadata", "tables"}:
        raise DatasetError("Dataset requires metadata and tables objects")
    if not isinstance(raw["metadata"], dict) or not isinstance(raw["tables"], dict):
        raise DatasetError("metadata and tables must be objects")
    if set(raw["tables"]) != set(TABLES):
        raise DatasetError("Dataset table names do not match the schema")
    for table, rows in raw["tables"].items():
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise DatasetError(f"{table} must contain an array of row objects")
        if any(not isinstance(r.get(f"{table}_id"), str) or not r[f"{table}_id"] for r in rows):
            raise DatasetError(f"{table} has an invalid primary key")
    return Dataset(raw["metadata"], raw["tables"])


def _cycles(graph: Mapping[str, set[str]]) -> list[list[str]]:
    completed: set[str] = set()
    active: dict[str, int] = {}
    path: list[str] = []
    found: set[tuple[str, ...]] = set()

    def visit(node: str) -> None:
        if node in active:
            cycle = path[active[node]:]
            rotations = [tuple(cycle[i:] + cycle[:i]) for i in range(len(cycle))]
            found.add(min(rotations))
            return
        if node in completed:
            return
        active[node] = len(path)
        path.append(node)
        for child in sorted(graph.get(node, set())):
            visit(child)
        path.pop()
        active.pop(node)
        completed.add(node)

    for node in sorted(graph):
        visit(node)
    return [list(cycle) for cycle in sorted(found)]


def validate_dataset(dataset: Dataset) -> JsonObject:
    errors: list[str] = []
    warnings: list[str] = []
    if set(dataset.tables) != set(TABLES):
        return {"valid": False, "errors": ["Missing or unknown tables"], "warnings": []}
    if not dataset.tables["institution"] or not dataset.tables["catalog_version"]:
        errors.append("Empty institution or catalog inventory")
    indexes = {t: dataset.index(t) for t in TABLES}
    for table, rows in dataset.tables.items():
        key = f"{table}_id"
        counts = Counter(r[key] for r in rows)
        errors.extend(f"Duplicate {table} ID: {pk}" for pk, count in counts.items() if count > 1)
        for row in rows:
            for column, target in FOREIGN_KEYS.items():
                value = row.get(column)
                if value is None or column == key:
                    continue
                if value not in indexes[target]:
                    errors.append(f"Missing reference {table}.{column}: {value}")
                    continue
                target_row = indexes[target][value]
                if "catalog_version_id" in row and "catalog_version_id" in target_row:
                    if row["catalog_version_id"] != target_row["catalog_version_id"]:
                        errors.append(f"Cross-catalog reference: {row[key]} -> {value}")
            for minimum, maximum in [("units_min", "units_max"), ("minimum_credits", "maximum_credits"), ("minimum_courses", "maximum_courses")]:
                low, high = row.get(minimum), row.get(maximum)
                if low is not None and (isinstance(low, bool) or not isinstance(low, (int, float)) or low < 0):
                    errors.append(f"Invalid {minimum} on {row[key]}")
                if low is not None and high is not None and isinstance(low, (int, float)) and isinstance(high, (int, float)) and high < low:
                    errors.append(f"Reversed interval on {row[key]}")
    unique_specs = {
        "campus": ("institution_id", "name"),
        "catalog_version": ("campus_id", "label"),
        "source_document": ("catalog_version_id", "source_url"),
        "program_version": ("program_id", "catalog_version_id"),
        "course": ("institution_id", "code"),
        "course_version": ("course_id", "catalog_version_id"),
        "ge_category": ("catalog_version_id", "code"),
        "ge_course_approval": ("ge_category_id", "course_version_id"),
    }
    for table, columns in unique_specs.items():
        keys = Counter(tuple(row.get(c) for c in columns) for row in dataset.tables[table])
        errors.extend(f"Duplicate natural key in {table}: {key}" for key, n in keys.items() if n > 1)
    for source in dataset.tables["source_document"]:
        try:
            date = datetime.fromisoformat(source["retrieved_at"])
            if date.tzinfo is None:
                raise ValueError("timezone missing")
        except (ValueError, TypeError, KeyError):
            errors.append(f"Invalid retrieval timestamp: {source['source_document_id']}")
    for row in dataset.tables["program_version"]:
        if row["requirements_fully_extracted"] and row["extraction_status"] != "complete":
            errors.append(f"False completion claim: {row['program_version_id']}")
    for table, owner_table in [("program_version", "program"), ("course_version", "course")]:
        for row in dataset.tables[table]:
            catalog = indexes["catalog_version"].get(row["catalog_version_id"])
            owner = indexes[owner_table].get(row[f"{owner_table}_id"])
            campus = indexes["campus"].get(catalog["campus_id"]) if catalog else None
            if campus and owner and campus["institution_id"] != owner["institution_id"]:
                errors.append(f"Cross-institution catalog assignment: {row[f'{table}_id']}")
    for row in dataset.tables["course_version"]:
        for prefix in ("prerequisite", "corequisite"):
            status = row[f"{prefix}_status"]
            if status == "published" and not row[f"{prefix}_text"]:
                errors.append(f"Published {prefix} has no text: {row['course_version_id']}")
        if row["extraction_status"] == "unresolved_reference":
            warnings.append(f"Unresolved course identity: {row['course_id']}")

    nodes = indexes["rule_node"]
    children: dict[str, list[Row]] = defaultdict(list)
    sets: dict[str, list[Row]] = defaultdict(list)
    for node in nodes.values():
        sets[node["rule_set_id"]].append(node)
        if node["parent_node_id"]:
            children[node["parent_node_id"]].append(node)
            parent = nodes.get(node["parent_node_id"])
            if parent and parent["rule_set_id"] != node["rule_set_id"]:
                errors.append(f"Cross-rule parent: {node['rule_node_id']}")
        if node["operator"] not in OPERATORS:
            errors.append(f"Unknown operator: {node['rule_node_id']}")
        if (node["operator"] == "course") != (node.get("course_version_id") is not None):
            errors.append(f"Invalid course leaf: {node['rule_node_id']}")
        if node["operator"] == "credits" and node.get("minimum_credits") is None:
            errors.append(f"Credit group lacks threshold: {node['rule_node_id']}")
        if node["operator"] == "course_count" and node.get("minimum_courses") is None:
            errors.append(f"Course-count group lacks threshold: {node['rule_node_id']}")
        if not isinstance(node.get("predicate"), dict):
            errors.append(f"Invalid predicate object: {node['rule_node_id']}")
    for rule in dataset.tables["rule_set"]:
        owners = sum(rule.get(c) is not None for c in ("program_version_id", "course_version_id", "policy_id"))
        if owners != 1:
            errors.append(f"Rule must have exactly one owner: {rule['rule_set_id']}")
        group = sets[rule["rule_set_id"]]
        roots = [n for n in group if n["parent_node_id"] is None]
        if len(roots) != 1:
            errors.append(f"Rule must have exactly one root: {rule['rule_set_id']}")
            continue
        reached: set[str] = set()
        pending = [roots[0]["rule_node_id"]]
        while pending:
            current = pending.pop()
            if current in reached:
                errors.append(f"Rule cycle: {current}")
                break
            reached.add(current)
            pending.extend(n["rule_node_id"] for n in children[current])
        if reached != {n["rule_node_id"] for n in group}:
            errors.append(f"Disconnected or cyclic rule: {rule['rule_set_id']}")
    for node in nodes.values():
        descendants = children[node["rule_node_id"]]
        operator = node["operator"]
        if operator in {"all", "any"} and not descendants:
            errors.append(f"Empty Boolean group: {node['rule_node_id']}")
        if operator in {"course", "condition", "unresolved"} and descendants:
            errors.append(f"Leaf has children: {node['rule_node_id']}")
        if operator in {"credits", "course_count"} and not descendants and not node["predicate"]:
            errors.append(f"Threshold lacks options or selector: {node['rule_node_id']}")
        positions = [child["position"] for child in descendants]
        if len(positions) != len(set(positions)):
            errors.append(f"Duplicate child position: {node['rule_node_id']}")

    prerequisite_graph: dict[str, set[str]] = defaultdict(set)
    concurrent_graph: dict[str, set[str]] = defaultdict(set)
    for node in nodes.values():
        rule = indexes["rule_set"].get(node["rule_set_id"])
        if not rule or not rule.get("course_version_id") or node["operator"] != "course":
            continue
        if rule["rule_type"] == "prerequisite" and node.get("timing") == "before":
            prerequisite_graph[rule["course_version_id"]].add(node["course_version_id"])
        elif rule["rule_type"] in {"prerequisite", "corequisite"}:
            concurrent_graph[rule["course_version_id"]].add(node["course_version_id"])
    prerequisite_cycles = _cycles(prerequisite_graph)
    concurrent_cycles = _cycles(concurrent_graph)
    if prerequisite_cycles:
        warnings.append("Potential prerequisite cycles detected; OR alternatives require interpretation")
    if concurrent_cycles:
        warnings.append("Concurrent-enrollment cycles detected; these are not automatically errors")

    def unit_interval(node: Row) -> tuple[float, float] | None:
        operator = node["operator"]
        if operator == "course":
            course = indexes["course_version"].get(node["course_version_id"])
            if course and course["units_min"] is not None:
                return course["units_min"], course["units_max"]
            return None
        if operator == "credits":
            return node["minimum_credits"], node["maximum_credits"] or node["minimum_credits"]
        intervals = [unit_interval(child) for child in children[node["rule_node_id"]]]
        if not intervals or any(interval is None for interval in intervals):
            return None
        concrete = [interval for interval in intervals if interval is not None]
        if operator == "all":
            return sum(low for low, _ in concrete), sum(high for _, high in concrete)
        if operator == "any" and node.get("maximum_courses") == 1:
            return min(low for low, _ in concrete), max(high for _, high in concrete)
        return None

    cs_total = {"verified": False, "method": "nominal published curriculum paths"}
    curriculum = next((r for r in dataset.tables["rule_set"] if r["rule_set_id"].endswith(":rule:cs-curriculum")), None)
    if curriculum:
        root = next((n for n in sets[curriculum["rule_set_id"]] if n["parent_node_id"] is None), None)
        if root and not errors:
            groups = children[root["rule_node_id"]]
            calculated = unit_interval(root)
            low, high = calculated if calculated else (None, None)
            cs_total = {"verified": low == 78 and high == 81, "minimum": low, "maximum": high,
                        "method": "Actual course-unit intervals and single-course choices, plus fixed 2-unit activity and 9-unit elective allocations; before degree-wide overlap",
                        "heading_conflict": "Heading says 78; table says 78–81"}
            if not cs_total["verified"]:
                errors.append("CS curriculum category units do not reconcile")
            for group in groups:
                interval = unit_interval(group)
                published = (group["minimum_credits"], group["maximum_credits"] or group["minimum_credits"])
                if interval is not None and interval != published:
                    errors.append(f"Course-derived units differ from published group: {group['title']}")
    return {
        "valid": not errors, "errors": errors, "warnings": warnings,
        "row_counts": {t: len(r) for t, r in dataset.tables.items()},
        "programs_complete": sum(r["requirements_fully_extracted"] for r in dataset.tables["program_version"]),
        "course_status_counts": dict(Counter(r["extraction_status"] for r in dataset.tables["course_version"])),
        "prerequisite_status_counts": dict(Counter(r["prerequisite_status"] for r in dataset.tables["course_version"])),
        "unresolved_rule_sets": [r["rule_set_id"] for r in dataset.tables["rule_set"] if r["verification_status"] != "verified"],
        "potential_prerequisite_cycles": prerequisite_cycles,
        "concurrent_cycles": concurrent_cycles,
        "cs_units": cs_total,
        "postgres_execution": "not_run; no PostgreSQL server was available in the execution environment",
        "coverage_status": "partial; structural consistency is not completeness or eligibility certification",
    }


def sql_literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise DatasetError("Nonfinite SQL number")
        return str(value)
    if isinstance(value, (list, dict)):
        return sql_literal(json.dumps(value, ensure_ascii=False, allow_nan=False)) + "::jsonb"
    if isinstance(value, str):
        if "\x00" in value:
            raise DatasetError("NUL is not valid PostgreSQL text")
        return "'" + value.replace("'", "''") + "'"
    raise DatasetError(f"Unsupported SQL value type: {type(value).__name__}")


def export_seed(dataset: Dataset) -> str:
    report = validate_dataset(dataset)
    if not report["valid"]:
        raise DatasetError("Dataset failed validation: " + "; ".join(report["errors"][:5]))
    statements = ["BEGIN;", "SET LOCAL search_path TO advising, public;", "SET LOCAL standard_conforming_strings = on;"]
    for table in TABLES:
        rows = dataset.tables[table]
        if not rows:
            continue
        columns = list(rows[0])
        if any(set(row) != set(columns) for row in rows):
            raise DatasetError(f"Inconsistent column set in {table}")
        if any(not re.fullmatch(r"[a-z][a-z0-9_]*", name) for name in columns):
            raise DatasetError("Unsafe SQL identifier")
        primary = f"{table}_id"
        update = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns if c != primary)
        for offset in range(0, len(rows), 100):
            group = rows[offset:offset + 100]
            values = ",\n".join("(" + ", ".join(sql_literal(r[c]) for c in columns) + ")" for r in group)
            statements.append(f"INSERT INTO {table} ({', '.join(columns)}) VALUES\n{values}\nON CONFLICT ({primary}) DO UPDATE SET {update};")
    statements.append("COMMIT;")
    return "\n\n".join(statements) + "\n"


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    name: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            name = stream.name
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def _rule_tree(dataset: Dataset, rule_id: str) -> JsonObject:
    nodes = [n for n in dataset.tables["rule_node"] if n["rule_set_id"] == rule_id]
    children: dict[str | None, list[Row]] = defaultdict(list)
    for node in nodes:
        children[node["parent_node_id"]].append(node)

    def visit(node: Row) -> JsonObject:
        result = {k: node[k] for k in ("rule_node_id", "operator", "title", "original_wording", "course_version_id", "minimum_credits", "maximum_credits", "minimum_courses", "maximum_courses", "minimum_grade", "timing", "predicate", "verification_status") if node.get(k) is not None}
        if children[node["rule_node_id"]]:
            result["children"] = [visit(c) for c in sorted(children[node["rule_node_id"]], key=lambda n: n["position"])]
        return result

    return visit(children[None][0])


def build_rag(dataset: Dataset) -> list[JsonObject]:
    report = validate_dataset(dataset)
    if not report["valid"]:
        raise DatasetError("Cannot build RAG from an invalid dataset")
    citations = dataset.index("citation")
    sources = dataset.index("source_document")
    courses = dataset.index("course_version")
    programs = dataset.index("program_version")
    rules_by_course: dict[str, list[str]] = defaultdict(list)
    for rule in dataset.tables["rule_set"]:
        if rule["course_version_id"]:
            rules_by_course[rule["course_version_id"]].append(rule["rule_set_id"])
    records: list[JsonObject] = []

    def append(record_id: str, title: str, text: str, type_: str, citation_id: str,
               status: str, program_ids: list[str], course_ids: list[str], **extra: Any) -> None:
        citation = citations[citation_id]
        source = sources[citation["source_document_id"]]
        records.append({
            "chunk_id": record_id + ":rag:v1", "institution_id": dataset.metadata["institution_id"],
            "catalog_version_id": source["catalog_version_id"], "program_ids": program_ids,
            "course_ids": course_ids, "content_type": type_, "title": title,
            "text": f"Sacramento State | 2026–2027 catalog | Batch 1, partial extraction.\n{text}",
            "source_url": source["source_url"], "source_section": citation["source_section"],
            "pdf_page": citation["pdf_page"], "retrieved_at": source["retrieved_at"],
            "verification_status": status, "sql_record_ids": [record_id],
            "source_evidence": {"citation_id": citation_id, "quote": citation["supporting_excerpt"],
                                "evidence_kind": citation["evidence_kind"]},
            "generated_summary_is_verbatim": False, **extra,
        })

    for row in dataset.tables["program_version"]:
        text = f"Official program listing: {row['official_name']}. Extraction status: {row['extraction_status']}.\n{row['coverage_note']}"
        append(row["program_version_id"], row["official_name"], text, "program", row["citation_id"],
               row["extraction_status"], [row["program_id"]], [])
    for row in dataset.tables["course_version"]:
        parts = [f"Course: {row['course_id']}; title: {row['title'] or 'not verified'}.",
                 f"Units: {row['units_min']}..{row['units_max']} (null means not extracted).",
                 f"Prerequisite evidence ({row['prerequisite_status']}): {row['prerequisite_text'] or 'not established'}",
                 f"Corequisite evidence ({row['corequisite_status']}): {row['corequisite_text'] or 'not established'}",
                 f"Enrollment restrictions captured: {row['enrollment_restrictions'] or 'none captured; not proof of no restrictions'}",
                 f"Typically offered ({row['term_availability_status']}): {row['term_availability_text'] or 'not established'}. Typical offering is not a guaranteed schedule.",
                 f"Authored description summary: {row['description_summary'] or 'not extracted'}.",
                 "Missing prerequisite text does not mean no prerequisites. Departmental and university rules may also apply."]
        append(row["course_version_id"], row["title"] or row["course_id"], "\n".join(parts), "course", row["citation_id"],
               "partial" if row["extraction_status"] == "details_partial" else row["extraction_status"], [], [row["course_id"]], rule_set_ids=rules_by_course[row["course_version_id"]])
    for row in dataset.tables["rule_set"]:
        tree = _rule_tree(dataset, row["rule_set_id"])
        pids = [programs[row["program_version_id"]]["program_id"]] if row["program_version_id"] else []
        cids = [courses[row["course_version_id"]]["course_id"]] if row["course_version_id"] else []
        cids.extend(courses[n["course_version_id"]]["course_id"] for n in dataset.tables["rule_node"] if n["rule_set_id"] == row["rule_set_id"] and n["course_version_id"])
        text = f"{row['title']}\nRule status: {row['verification_status']}. Evaluate the full nested rule; options are not all mandatory. Credit choices require distinct course allocation and permitted overlap.\n"
        if row["original_wording"]:
            text += "Source requirement wording, whitespace normalized: " + row["original_wording"] + "\n"
        text += "Structured extraction:\n" + json.dumps(tree, ensure_ascii=False)
        append(row["rule_set_id"], row["title"], text, "requirement_group", row["citation_id"], row["verification_status"], pids, sorted(set(cids)), rule_tree=tree)
    for row in dataset.tables["policy"]:
        append(row["policy_id"], row["title"], row["summary"] + "\nStatus: " + row["verification_status"],
               "policy", row["citation_id"], row["verification_status"], [], [])
    for row in dataset.tables["ge_category"]:
        approved = [r["course_version_id"] for r in dataset.tables["ge_course_approval"] if r["ge_category_id"] == row["ge_category_id"]]
        text = f"GE {row['code']}: {row['name']}. Published category minimum: {row['minimum_units']}. Division: {row['division']}. {row['qualification']}\nApproved catalog course IDs: " + ", ".join(courses[c]["course_id"] for c in approved)
        append(row["ge_category_id"], "GE " + row["code"] + ": " + row["name"], text, "ge_category", row["citation_id"], "partial", [], [courses[c]["course_id"] for c in approved])
    for row in dataset.tables["program_ge_rule"]:
        append(row["program_ge_rule_id"], "Program GE: " + row["rule_kind"], row["summary"] + "\nConditions: " + json.dumps(row["condition"]),
               "program_ge_rule", row["citation_id"], row["verification_status"], [programs[row["program_version_id"]]["program_id"]], [courses[row["course_version_id"]]["course_id"]] if row["course_version_id"] else [])
    for row in dataset.tables["extraction_issue"]:
        if row["citation_id"]:
            append(row["extraction_issue_id"], "Unresolved: " + row["issue_type"], row["description"], "extraction_issue", row["citation_id"], "unresolved", [], [], affected_record_ids=row["affected_record_ids"])
    return records


def _table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    def format_cell(cell: Any) -> str:
        text = str(cell) if cell is not None else "Not extracted"
        escaped = html.escape(text)
        if text.startswith("https://"):
            return f'<a href="{escaped}">Official source</a>'
        return escaped
    body = "".join("<tr>" + "".join("<td>" + format_cell(cell) + "</td>" for cell in row) + "</tr>" for row in rows)
    return f"<div class='table'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def _page(title: str, body: str) -> str:
    return "<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>" + html.escape(title) + "</title><style>body{font:15px/1.55 system-ui,sans-serif;color:#17332c;background:#f6f8f5;max-width:1400px;margin:40px auto;padding:0 28px}h1{font-size:32px}h2{margin-top:38px}a{color:#075c51}table{width:100%;border-collapse:collapse;background:white;font-size:13px}td,th{text-align:left;vertical-align:top;padding:11px;border-bottom:1px solid #dce3de;overflow-wrap:anywhere}th{background:#dce9e1}.table{overflow:auto}details{background:#fff;border:1px solid #dce3de;padding:16px;margin:14px 0}summary{cursor:pointer;font-weight:650}.notice{padding:18px;background:#fff0cd;border-left:5px solid #c9912c}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}small{color:#566b64}@media print{body{margin:0;background:white}details{break-inside:avoid}.table{overflow:visible}}</style><body><h1>" + html.escape(title) + "</h1>" + body + "</body></html>"


def write_reports(dataset: Dataset, report: JsonObject, directory: Path) -> None:
    citations = dataset.index("citation")
    sources = dataset.index("source_document")
    source_url = lambda citation_id: sources[citations[citation_id]["source_document_id"]]["source_url"]
    courses = dataset.index("course_version")
    body = "<p>2026–2027 catalog · Batch 1 · Retrieved " + html.escape(dataset.metadata["retrieved_at"]) + "</p><p class='notice'>Partial extraction. No program is certified complete. Course identity records and GE approvals do not establish a full course description or enrollment eligibility.</p><p><a href='coverage.html'>Program coverage</a> · <a href='validation_report.html'>Validation and unresolved issues</a></p>"
    body += "<h2>Computer Science requirement groups</h2>"
    for rule in dataset.tables["rule_set"]:
        if rule["program_version_id"]:
            rows = []
            nodes = [n for n in dataset.tables["rule_node"] if n["rule_set_id"] == rule["rule_set_id"]]
            for node in nodes:
                cv = courses.get(node["course_version_id"])
                bounds = f"units {node['minimum_credits']}..{node['maximum_credits']}; courses {node['minimum_courses']}..{node['maximum_courses']}"
                rows.append([node["title"], node["operator"], cv["title"] if cv else "", bounds.replace("None", "unspecified"), node["minimum_grade"], json.dumps(node["predicate"], ensure_ascii=False), node["verification_status"]])
            url = html.escape(source_url(rule["citation_id"]))
            body += "<details open><summary>" + html.escape(rule["title"]) + f'</summary><p><a href="{url}">Official requirements source</a></p>' + _table(["Requirement / option", "Logic", "Course title", "Threshold", "Grade", "Qualifying conditions", "Status"], rows) + "</details>"
    body += "<h2>University and graduation rules</h2>" + _table(["Policy", "Summary", "Status", "Source"], [[r["title"],r["summary"],r["verification_status"],source_url(r["citation_id"])] for r in dataset.tables["policy"]])
    body += "<h2>Computer Science GE overlaps and exceptions</h2>" + _table(["Type", "Rule", "Conditions", "Status"], [[r["rule_kind"],r["summary"],json.dumps(r["condition"]),r["verification_status"]] for r in dataset.tables["program_ge_rule"]])
    body += "<h2>Courses with extracted details</h2><p>Descriptions below are authored summaries. Source prerequisite wording is preserved separately. Missing prerequisites mean not found in the retrieved portion, not an explicit statement of no prerequisites.</p>"
    detailed = [r for r in dataset.tables["course_version"] if r["extraction_status"] == "details_partial"]
    body += _table(["Code", "Title / summary", "Units", "Prerequisites", "Corequisites", "Enrollment restrictions", "Typical terms", "Source"], [[r["course_id"].split(":")[-1], r["title"] + (" — " + r["description_summary"] if r["description_summary"] else ""), f"{r['units_min']}–{r['units_max']}", r["prerequisite_text"] or r["prerequisite_status"], r["corequisite_text"] or r["corequisite_status"], r["enrollment_restrictions"], r["term_availability_text"] or r["term_availability_status"], source_url(r["citation_id"])] for r in detailed])
    body += "<h2>Current numbered GE course approvals</h2><p>GE list membership is captured. Approval lists for every additional graduation designation remain incomplete. A course listed in multiple areas does not automatically provide duplicate earned credit.</p>"
    for category in dataset.tables["ge_category"]:
        rows = [courses[a["course_version_id"]] for a in dataset.tables["ge_course_approval"] if a["ge_category_id"] == category["ge_category_id"]]
        body += "<details><summary>" + html.escape(category["code"] + " " + category["name"]) + f" — {len(rows)} approvals</summary><p>" + html.escape(category["qualification"]) + "</p>" + _table(["Course", "Title", "Course detail status"], [[r["course_id"].split(":")[-1],r["title"],r["extraction_status"]] for r in rows]) + "</details>"
    atomic_write(directory / "requirements.html", _page("Sacramento State advising dataset", body))
    counts = Counter(r["program_kind"] for r in dataset.tables["program"])
    coverage = "<p class='notice'>233 discovered listings: " + html.escape(str(dict(counts))) + ". Parenthetical variants are preserved, but their concentration/track classification is pending. These counts are not counts of distinct base majors. 232 unique listings came from the central index; the department-only Musical Theatre minor is additional.</p><p>CS major and minor: curriculum and entry/grade rules structured, still partial. Every other listing: inventory only. Department-by-department reconciliation remains open. Nursing and blended pathways may duplicate underlying degree coverage.</p>"
    coverage += _table(["Official listing", "Coverage", "Fully extracted?", "Official discovery source", "Page", "Stable program ID"], [[r["official_name"],r["extraction_status"],r["requirements_fully_extracted"],source_url(r["citation_id"]),citations[r["citation_id"]]["pdf_page"],r["program_id"]] for r in dataset.tables["program_version"]])
    atomic_write(directory / "coverage.html", _page("Program inventory and coverage", coverage))
    validation = "<p class='notice'>Structural validation: " + ("PASS" if report["valid"] else "FAIL") + ". Source and coverage issues remain unresolved. PostgreSQL execution was not available; no database execution test is claimed.</p><pre>" + html.escape(json.dumps(report,indent=2,ensure_ascii=False)) + "</pre>"
    validation += _table(["Issue", "Severity", "Details", "Status"], [[r["issue_type"],r["severity"],r["description"],r["resolution_status"]] for r in dataset.tables["extraction_issue"]])
    atomic_write(directory / "validation_report.html", _page("Validation and coverage limits", validation))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate and export the Sacramento State catalog batch")
    parser.add_argument("action", choices=("validate", "export"))
    parser.add_argument("--dataset", type=Path, default=Path("dataset.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    try:
        dataset = load_dataset(args.dataset)
        report = validate_dataset(dataset)
        atomic_write(args.output_dir / "validation.json", json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        if not report["valid"]:
            print(json.dumps(report), file=sys.stderr)
            return 1
        if args.action == "export":
            seed = export_seed(dataset)
            rag = build_rag(dataset)
            atomic_write(args.output_dir / "seed.sql", seed)
            atomic_write(args.output_dir / "rag.jsonl", "".join(json.dumps(r,ensure_ascii=False) + "\n" for r in rag))
            write_reports(dataset, report, args.output_dir)
            manifest = {"batch_id": dataset.metadata["batch_id"], "catalog_version_id": dataset.metadata["catalog_version_id"], "rag_records":len(rag), "coverage":"partial", "table_counts":report["row_counts"], "seed_sha256":hashlib.sha256(seed.encode()).hexdigest()}
            atomic_write(args.output_dir / "manifest.json", json.dumps(manifest,indent=2) + "\n")
        print(json.dumps({"valid": True, "rows": sum(report["row_counts"].values()), "warnings": len(report["warnings"])}))
        return 0
    except (DatasetError, OSError, KeyError, TypeError, RecursionError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
