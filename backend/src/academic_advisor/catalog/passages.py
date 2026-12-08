"""Normalize an archived catalog page into quotable passages (deterministic).

The passage index quotes official pages; it never interprets them. This
reader walks the page's main content element (the manifest's
``main_content_element_id``) in document order and turns it into text units:

* headings (``h2``-``h6``) open sections; the page heading comes first in
  every heading path;
* a course block (``div.courseblock``) is its own section, headed by its
  title line (code, title, units);
* a table row is one line, its non-empty cells joined by `` | ``;
* paragraphs, list items, definition terms and descriptions, and other text
  are one line each, whitespace-normalized;
* navigation, elements marked ``hidden`` or ``aria-hidden``, scripts and
  styles are skipped.

Consecutive lines of one section are packed into passages of at most
:data:`SOFT_LIMIT` characters (a longer line is split at sentence ends, and
a longer sentence at word boundaries, never above :data:`HARD_LIMIT`). The
text of a passage is exactly what is stored and quoted, and each passage
records the element path and position of its first line. Identical passages
of one page (same headings, same text) are kept once.
:data:`NORMALIZER_VERSION` changes whenever the output for the same page may
change.
"""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Final

from academic_advisor.catalog.extraction.dom import (
    BLOCK,
    Element,
    TextNode,
    normalize_space,
    parse_html,
)
from academic_advisor.domain.passages import NORMALIZER_VERSION

#: Target size of a passage; lines are packed until the next would exceed it.
SOFT_LIMIT: Final = 900
#: No passage is longer than this.
HARD_LIMIT: Final = 1600
MAX_HEADING_LENGTH: Final = 300
MAX_HEADING_DEPTH: Final = 6
_HEADINGS: Final = {"h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
_LINE_ELEMENTS: Final = frozenset(
    {"p", "li", "dt", "dd", "pre", "blockquote", "figcaption", "address"}
)
_TABLE_PARTS: Final = frozenset(
    {"table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption"}
)
_STRUCTURAL: Final = BLOCK | _TABLE_PARTS
_SKIPPED_TAGS: Final = frozenset({"nav", "form", "button", "select", "option"})
_SENTENCE_END: Final = re.compile(r"(?<=[.!?;])\s+")


@dataclass(frozen=True, slots=True, kw_only=True)
class PassageDraft:
    """One passage before it gets its key and provenance."""

    heading_path: tuple[str, ...]
    body_text: str
    #: Element path and position of the passage's first line.
    locator: str


@dataclass(frozen=True, slots=True, kw_only=True)
class PassageReading:
    normalizer_version: str
    passages: tuple[PassageDraft, ...]
    #: Why the page yielded nothing, if it did not.
    problem: str | None


@dataclass(frozen=True, slots=True)
class _Line:
    heading_path: tuple[str, ...]
    text: str
    element: Element


def clean_text(text: str) -> str:
    """Whitespace-normalized text without control or format characters."""
    kept = "".join(
        " " if unicodedata.category(ch) in {"Cc", "Cf", "Zl", "Zp"} else ch
        for ch in text
    )
    return normalize_space(kept)


def read_passages(
    html: str, *, main_content_element_id: str, page_heading: str
) -> PassageReading:
    """The passages of a decoded page (pure: same input, same output)."""
    heading = clean_text(page_heading)[:MAX_HEADING_LENGTH].strip()
    if not heading:
        return PassageReading(
            normalizer_version=NORMALIZER_VERSION,
            passages=(),
            problem="The page has no heading.",
        )
    document = parse_html(html)
    main = document.element_by_id(main_content_element_id)
    if main is None:
        return PassageReading(
            normalizer_version=NORMALIZER_VERSION,
            passages=(),
            problem=f"The page has no #{main_content_element_id} element.",
        )
    lines = list(_Walker(heading).lines(main))
    passages = _pack(lines)
    return PassageReading(
        normalizer_version=NORMALIZER_VERSION,
        passages=passages,
        problem=None if passages else "The main content holds no text.",
    )


class _Walker:
    def __init__(self, page_heading: str) -> None:
        self._page = page_heading
        self._sections: list[tuple[int, str]] = []
        self._excluded: Element | None = None

    def _path(self) -> tuple[str, ...]:
        return (self._page, *(text for _, text in self._sections))

    def lines(self, element: Element) -> Iterator[_Line]:
        for child in element.children:
            if isinstance(child, TextNode):
                text = clean_text(child.text)
                if text:
                    yield _Line(self._path(), text, element)
                continue
            if child is self._excluded or _skipped(child):
                continue
            tag = child.tag
            if tag in _HEADINGS:
                self._open_section(_HEADINGS[tag], child)
                continue
            if tag == "h1":
                continue
            if child.has_class("courseblock"):
                yield from self._course_block(child)
                continue
            if child.attrs.get("role") == "tabpanel":
                saved = self._sections
                self._sections = []
                try:
                    yield from self.lines(child)
                finally:
                    self._sections = saved
                continue
            if tag == "tr":
                text = _row_text(child)
                if text:
                    yield _Line(self._path(), text, child)
                continue
            if tag in _LINE_ELEMENTS or not _has_structure(child):
                text = clean_text(child.text())
                if text:
                    yield _Line(self._path(), text, child)
                continue
            yield from self.lines(child)

    def _open_section(self, level: int, element: Element) -> None:
        text = _heading_text(element)
        while self._sections and self._sections[-1][0] >= level:
            self._sections.pop()
        if text and len(self._sections) < MAX_HEADING_DEPTH:
            self._sections.append((level, text))

    def _course_block(self, block: Element) -> Iterator[_Line]:
        """A course block is one section headed by its title line."""
        title_element = block.first("p", "courseblocktitle")
        title = ("" if title_element is None else clean_text(title_element.text()))[
            :MAX_HEADING_LENGTH
        ].strip()
        saved, excluded = self._sections, self._excluded
        self._sections = [(1, title)] if title else list(saved)
        self._excluded = title_element
        try:
            yield from self.lines(block)
        finally:
            self._sections, self._excluded = saved, excluded


def _heading_text(element: Element) -> str:
    """A heading's text without footnote marks (``<sup>``)."""
    parts: list[str] = []
    stack: list[Element | TextNode] = [element]
    while stack:
        node = stack.pop()
        if isinstance(node, TextNode):
            parts.append(node.text)
        elif node.tag == "br":
            parts.append(" ")
        elif node.tag != "sup":
            stack.extend(reversed(node.children))
    return clean_text("".join(parts))[:MAX_HEADING_LENGTH].strip()


def _skipped(element: Element) -> bool:
    return (
        element.tag in _SKIPPED_TAGS
        or element.has_class("hidden")
        or element.attrs.get("aria-hidden", "").lower() == "true"
        or "display:none" in element.attrs.get("style", "").replace(" ", "").lower()
    )


def _has_structure(element: Element) -> bool:
    """Whether a block or table element sits anywhere inside ``element``."""
    return any(
        descendant is not element and descendant.tag in _STRUCTURAL
        for descendant in element.iter()
    )


def _row_text(row: Element) -> str:
    cells = [
        clean_text(cell.text())
        for cell in row.elements()
        if cell.tag in {"td", "th"} and not _skipped(cell)
    ]
    return " | ".join(cell for cell in cells if cell)


def _locator(element: Element) -> str:
    where = f"{element.path()} (line {element.line}, column {element.column})"
    return where if len(where) <= 1000 else where[-1000:].strip()


def _pieces(text: str) -> list[str]:
    """Split one line into parts of at most HARD_LIMIT characters."""
    if len(text) <= HARD_LIMIT:
        return [text]
    parts: list[str] = []
    for sentence in _SENTENCE_END.split(text):
        if len(sentence) <= HARD_LIMIT:
            parts.append(sentence)
            continue
        current = ""
        for word in sentence.split(" "):
            while len(word) > HARD_LIMIT:
                if current:
                    parts.append(current)
                    current = ""
                parts.append(word[:HARD_LIMIT])
                word = word[HARD_LIMIT:]
            candidate = f"{current} {word}" if current else word
            if len(candidate) > HARD_LIMIT:
                parts.append(current)
                current = word
            else:
                current = candidate
        if current:
            parts.append(current)
    return [part for part in parts if part]


def _pack(lines: list[_Line]) -> tuple[PassageDraft, ...]:
    drafts: list[PassageDraft] = []
    seen: set[tuple[tuple[str, ...], str]] = set()
    path: tuple[str, ...] | None = None
    buffer: list[str] = []
    first: Element | None = None

    def flush() -> None:
        nonlocal buffer, first
        if buffer and path is not None and first is not None:
            body = "\n".join(buffer)
            if (path, body) not in seen:
                seen.add((path, body))
                drafts.append(
                    PassageDraft(
                        heading_path=path, body_text=body, locator=_locator(first)
                    )
                )
        buffer = []
        first = None

    for line in lines:
        if line.heading_path != path:
            flush()
            path = line.heading_path
        for piece in _pieces(line.text):
            size = sum(len(b) + 1 for b in buffer) + len(piece)
            if buffer and size > SOFT_LIMIT:
                flush()
            if not buffer:
                first = line.element
            buffer.append(piece)
    flush()
    return tuple(drafts)
