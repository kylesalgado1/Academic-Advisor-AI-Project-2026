"""Structural checks over the migrated schema, read from SQLite's catalog."""

import re
import sqlite3
import unittest
from pathlib import Path
from typing import ClassVar

from tests.synthetic_catalog import migrated_database, rows

DATABASE_DOC = Path(__file__).resolve().parents[2] / "docs" / "database.md"
INTERNAL_TABLES = {"sqlite_sequence"}
#: FTS5 virtual tables: SQLite's own structures, not keyed, timestamped, or
#: constrained like stored tables (their shadow tables are internal too).
VIRTUAL_TABLES = {"passage_fts"}


def is_fts_shadow(name: str) -> bool:
    return any(name.startswith(f"{virtual}_") for virtual in VIRTUAL_TABLES)


def table_names(connection: sqlite3.Connection) -> list[str]:
    return [
        str(name)
        for (name,) in rows(
            connection,
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name",
        )
        if name not in INTERNAL_TABLES and not is_fts_shadow(str(name))
    ]


class SchemaStructureTests(unittest.TestCase):
    db: ClassVar[sqlite3.Connection]
    tables: ClassVar[list[str]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.db = migrated_database()
        cls.tables = table_names(cls.db)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.db.close()

    def test_expected_number_of_tables(self) -> None:
        self.assertEqual(len(self.tables), 44, self.tables)

    def test_virtual_tables_are_exactly_the_full_text_indexes(self) -> None:
        virtual = {
            str(name)
            for (name,) in rows(
                self.db,
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND sql LIKE 'CREATE VIRTUAL TABLE%'",
            )
        }
        self.assertEqual(virtual, VIRTUAL_TABLES)

    def test_every_table_has_a_primary_key(self) -> None:
        for table in set(self.tables) - VIRTUAL_TABLES:
            columns = rows(self.db, f"PRAGMA table_info({table})")
            with self.subTest(table=table):
                self.assertTrue(any(column[5] for column in columns))

    def test_every_foreign_key_resolves_to_a_unique_parent_key(self) -> None:
        # foreign_key_check raises "foreign key mismatch" for any foreign key
        # whose parent columns are not a primary key or unique index.
        for table in self.tables:
            with self.subTest(table=table):
                self.assertEqual(
                    rows(self.db, f"PRAGMA foreign_key_check({table})"), []
                )

    def test_every_foreign_key_is_indexed_on_the_child_side(self) -> None:
        for table in self.tables:
            leading = self._leading_indexed_columns(table)
            for key in self._foreign_keys(table):
                with self.subTest(table=table, foreign_key=key):
                    self.assertIn(key[0], leading)

    def test_every_timestamp_column_checks_the_canonical_format(self) -> None:
        for table in self.tables:
            sql = str(
                rows(self.db, "SELECT sql FROM sqlite_master WHERE name = ?", (table,))[
                    0
                ][0]
            )
            for column in rows(self.db, f"PRAGMA table_info({table})"):
                name = str(column[1])
                if not name.endswith("_at"):
                    continue
                with self.subTest(table=table, column=name):
                    self.assertIn(
                        f"strftime('%Y-%m-%dT%H:%M:%fZ', {name}) IS {name}", sql
                    )
                    self.assertIn(f"datetime({name}, '+0 seconds')", sql)

    def test_every_table_is_documented(self) -> None:
        document = DATABASE_DOC.read_text(encoding="utf-8")
        documented = set(re.findall(r"`([a-z_]+)`", document))
        self.assertEqual(sorted(set(self.tables) - documented), [])

    def _foreign_keys(self, table: str) -> list[tuple[str, ...]]:
        keys: dict[int, list[tuple[int, str]]] = {}
        for row in rows(self.db, f"PRAGMA foreign_key_list({table})"):
            key_id, sequence, child_column = (
                int(str(row[0])),
                int(str(row[1])),
                str(row[3]),
            )
            keys.setdefault(key_id, []).append((sequence, child_column))
        return [
            tuple(column for _, column in sorted(columns)) for columns in keys.values()
        ]

    def _leading_indexed_columns(self, table: str) -> set[str]:
        leading: set[str] = set()
        for column in rows(self.db, f"PRAGMA table_info({table})"):
            if column[5] == 1 and str(column[2]).upper() == "INTEGER":
                leading.add(str(column[1]))  # rowid alias
        for index in rows(self.db, f"PRAGMA index_list({table})"):
            name, partial = str(index[1]), int(str(index[4]))
            if partial:
                continue
            first = rows(self.db, f"PRAGMA index_info({name})")
            if first and first[0][2] is not None:
                leading.add(str(first[0][2]))
        return leading


if __name__ == "__main__":
    unittest.main()
