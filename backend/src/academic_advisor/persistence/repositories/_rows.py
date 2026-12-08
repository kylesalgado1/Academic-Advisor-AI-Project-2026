"""Typed, checked access to result rows.

SQLite returns untyped values. Every accessor checks the stored type before
handing a value to domain code, so a repository's return type is a promise
that holds at run time, not only for the type checker.
"""

import sqlite3
from datetime import datetime
from enum import StrEnum

from academic_advisor.persistence.errors import CorruptDataError
from academic_advisor.persistence.timestamps import parse_timestamp


class Row:
    __slots__ = ("_row",)

    def __init__(self, row: sqlite3.Row) -> None:
        self._row = row

    def _value(self, key: str) -> object:
        value: object = self._row[key]
        return value

    def _corrupt(self, key: str, expected: str) -> CorruptDataError:
        return CorruptDataError(
            f"Column {key!r} holds {type(self._value(key)).__name__}, "
            f"expected {expected}."
        )

    def integer(self, key: str) -> int:
        value = self._value(key)
        if type(value) is not int:
            raise self._corrupt(key, "an integer")
        return value

    def optional_integer(self, key: str) -> int | None:
        return None if self._value(key) is None else self.integer(key)

    def number(self, key: str) -> float:
        """A REAL or INTEGER value as a float (for example a computed rank)."""
        value = self._value(key)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise self._corrupt(key, "a number")
        return float(value)

    def text(self, key: str) -> str:
        value = self._value(key)
        if not isinstance(value, str):
            raise self._corrupt(key, "text")
        return value

    def optional_text(self, key: str) -> str | None:
        return None if self._value(key) is None else self.text(key)

    def blob(self, key: str) -> bytes:
        value = self._value(key)
        if not isinstance(value, bytes):
            raise self._corrupt(key, "a blob")
        return value

    def flag(self, key: str) -> bool:
        value = self.integer(key)
        if value not in (0, 1):
            raise self._corrupt(key, "0 or 1")
        return value == 1

    def timestamp(self, key: str) -> datetime:
        try:
            return parse_timestamp(self.text(key))
        except ValueError as exc:
            raise self._corrupt(key, "a canonical UTC timestamp") from exc

    def optional_timestamp(self, key: str) -> datetime | None:
        return None if self._value(key) is None else self.timestamp(key)

    def member[E: StrEnum](self, kind: type[E], key: str) -> E:
        try:
            return kind(self.text(key))
        except ValueError as exc:
            raise self._corrupt(key, f"a {kind.__name__} value") from exc

    def optional_member[E: StrEnum](self, kind: type[E], key: str) -> E | None:
        return None if self._value(key) is None else self.member(kind, key)
