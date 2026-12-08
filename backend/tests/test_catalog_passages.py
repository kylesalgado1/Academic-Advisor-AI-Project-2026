"""The page-to-passage normalizer and passage keys (pure, SYNTHETIC pages)."""

import unittest

from academic_advisor.catalog.passages import (
    HARD_LIMIT,
    SOFT_LIMIT,
    clean_text,
    read_passages,
)
from academic_advisor.domain import InvalidInputError
from academic_advisor.domain.passages import (
    NORMALIZER_VERSION,
    EditionSpan,
    NewPassage,
    passage_key,
    passage_text_sha256,
)
from tests.passage_fixtures import passage_page
from tests.publication_fixtures import page_text


def page(body: str) -> str:
    return (
        "<html><body><h1>SYNTHETIC Page</h1><nav>SYNTHETIC menu</nav>"
        f'<div id="content">{body}</div><p>outside the main content</p>'
        "</body></html>"
    )


def read(
    body: str, heading: str = "SYNTHETIC Page"
) -> list[tuple[tuple[str, ...], str]]:
    reading = read_passages(
        page(body), main_content_element_id="content", page_heading=heading
    )
    return [(p.heading_path, p.body_text) for p in reading.passages]


class NormalizerTests(unittest.TestCase):
    def test_sections_follow_headings_and_skip_hidden_and_navigation(self) -> None:
        reading = read_passages(
            passage_page("general_education.html"),
            main_content_element_id="content",
            page_heading="General Education",
        )
        self.assertIsNone(reading.problem)
        self.assertEqual(reading.normalizer_version, NORMALIZER_VERSION)
        paths = [p.heading_path for p in reading.passages]
        self.assertEqual(
            paths,
            [
                ("General Education",),
                ("General Education", "Placement Into Mathematics"),
                ("General Education", "Transfer Credit"),
                (
                    "General Education",
                    "Overlap Between General Education and Majors/Minors",
                ),
                (
                    "General Education",
                    "Overlap Between General Education and Majors/Minors",
                    "Area Courses",
                ),
                ("General Education", "SYNTHETIC Sample Roadmap"),
            ],
        )
        text = "\n".join(p.body_text for p in reading.passages)
        self.assertNotIn("hidden SYNTHETIC sentence", text)
        self.assertNotIn("On this page", text)
        self.assertNotIn("Code | Title", text)
        area = reading.passages[4]
        self.assertEqual(
            area.body_text,
            "SYNG 1 | SYNTHETIC Area Writing | 3\n"
            "SYNG 2 | SYNTHETIC Area Reasoning | 3",
        )
        self.assertIn("table[1]/tbody[1]/tr[2]", area.locator)
        self.assertRegex(area.locator, r"\(line [0-9]+, column [0-9]+\)$")

    def test_course_blocks_are_sections_headed_by_their_title(self) -> None:
        reading = read_passages(
            page_text("courses_syn.html"),
            main_content_element_id="content",
            page_heading="Synthetic Studies (SYN)",
        )
        by_heading = {p.heading_path[-1]: p.body_text for p in reading.passages}
        self.assertEqual(
            by_heading["SYN 20. SYNTHETIC Sequel. 3 Units"],
            "Prerequisite(s): SYN 10.\nSYNTHETIC sequel description.",
        )
        self.assertTrue(
            all(len(p.heading_path) == 2 for p in reading.passages),
            [p.heading_path for p in reading.passages],
        )

    def test_text_outside_the_main_content_is_never_read(self) -> None:
        passages = read("<p>Inside.</p>")
        self.assertEqual(passages, [(("SYNTHETIC Page",), "Inside.")])

    def test_long_text_is_packed_and_split_within_the_limits(self) -> None:
        sentence = "SYNTHETIC sentence with several invented words. "
        long_paragraph = "<p>" + sentence * 80 + "</p>"
        many_short = "".join(f"<li>SYNTHETIC item {i}</li>" for i in range(200))
        word = "".join(chr(97 + (i * 7) % 26) for i in range(HARD_LIMIT * 2 + 5))
        unbroken = f"<p>{word}</p>"
        passages = read(
            f"<h2>A</h2>{long_paragraph}<h2>B</h2><ul>{many_short}</ul>"
            f"<h2>C</h2>{unbroken}"
        )
        for _, body in passages:
            self.assertLessEqual(len(body), HARD_LIMIT)
        b_parts = [body for path, body in passages if path[-1] == "B"]
        self.assertGreater(len(b_parts), 1)
        self.assertTrue(all(len(body) <= SOFT_LIMIT for body in b_parts))
        joined = "\n".join(b_parts).split("\n")
        self.assertEqual(joined, [f"SYNTHETIC item {i}" for i in range(200)])
        c_parts = [body for path, body in passages if path[-1] == "C"]
        self.assertEqual("".join(c_parts), word)

    def test_identical_passages_of_a_section_are_kept_once(self) -> None:
        passages = read(
            "<h2>A</h2><p>Same SYNTHETIC text.</p>"
            "<h2>B</h2><p>Other.</p>"
            "<h2>A</h2><p>Same SYNTHETIC text.</p>"
            "<h2>C</h2><p>Same SYNTHETIC text.</p>"
        )
        self.assertEqual(
            passages,
            [
                (("SYNTHETIC Page", "A"), "Same SYNTHETIC text."),
                (("SYNTHETIC Page", "B"), "Other."),
                (("SYNTHETIC Page", "C"), "Same SYNTHETIC text."),
            ],
        )

    def test_footnote_marks_tab_panels_and_control_characters(self) -> None:
        control = chr(2) + "marked" + chr(3) + chr(0x200B)
        passages = read(
            "<h2>Requirements<sup>4</sup></h2><p>Rule " + control + " text.</p>"
            '<div role="tabpanel"><p>Roadmap text.</p></div>'
        )
        self.assertEqual(
            passages,
            [
                (("SYNTHETIC Page", "Requirements"), "Rule marked text."),
                (("SYNTHETIC Page",), "Roadmap text."),
            ],
        )
        self.assertEqual(clean_text(" a\tb\n" + chr(0xA0) + "c "), "a b c")

    def test_pages_without_content_or_heading_yield_a_problem(self) -> None:
        missing = read_passages(
            "<html><body><p>x</p></body></html>",
            main_content_element_id="content",
            page_heading="SYNTHETIC",
        )
        self.assertEqual(missing.passages, ())
        self.assertIn("#content", missing.problem or "")
        empty = read_passages(
            page("   "), main_content_element_id="content", page_heading="X"
        )
        self.assertEqual(empty.problem, "The main content holds no text.")
        no_heading = read_passages(
            page("<p>x</p>"), main_content_element_id="content", page_heading="  "
        )
        self.assertEqual(no_heading.problem, "The page has no heading.")

    def test_reading_is_deterministic(self) -> None:
        html = passage_page("general_education.html")
        first = read_passages(
            html, main_content_element_id="content", page_heading="GE"
        )
        second = read_passages(
            html, main_content_element_id="content", page_heading="GE"
        )
        self.assertEqual(first, second)


class PassageKeyTests(unittest.TestCase):
    def key(self, **changes: object) -> str:
        values: dict[str, object] = {
            "university_key": "synthetic-university",
            "source_key": "general-education",
            "edition": EditionSpan(2091, 2092),
            "heading_path": ("General Education", "Transfer Credit"),
            "body_text": "SYNTHETIC text.",
        }
        values.update(changes)
        return passage_key(**values)  # type: ignore[arg-type]

    def test_keys_are_stable_and_depend_on_identity_and_content(self) -> None:
        key = self.key()
        self.assertEqual(key, self.key())
        self.assertRegex(
            key, r"^synthetic-university:general-education:2091-2092:[0-9a-f]{16}$"
        )
        variants = {
            self.key(university_key="other-synthetic-university"),
            self.key(source_key="courses-syn"),
            self.key(edition=EditionSpan(2092, 2093)),
            self.key(heading_path=("General Education",)),
            self.key(body_text="SYNTHETIC text!"),
        }
        self.assertEqual(len(variants), 5)
        self.assertNotIn(key, variants)

    def test_new_passage_validates_its_fields(self) -> None:
        good = NewPassage(
            passage_key=self.key(),
            ordinal=1,
            heading_path=("A",),
            body_text="text",
            locator="p[1] (line 1, column 1)",
        )
        self.assertEqual(good.text_sha256, passage_text_sha256("A", "text"))
        bad: list[dict[str, object]] = [
            {"passage_key": "not a key"},
            {"ordinal": 0},
            {"heading_path": ()},
            {"heading_path": ("",)},
            {"body_text": ""},
            {"body_text": " padded "},
            {"body_text": "x" * 4001},
            {"locator": "two\nlines"},
        ]
        for change in bad:
            values: dict[str, object] = {
                "passage_key": self.key(),
                "ordinal": 1,
                "heading_path": ("A",),
                "body_text": "text",
                "locator": "p[1]",
            }
            values.update(change)
            with self.subTest(change=change), self.assertRaises(InvalidInputError):
                NewPassage(**values)  # type: ignore[arg-type]

    def test_edition_span_parsing_and_bounds(self) -> None:
        self.assertEqual(EditionSpan.parse(" 2091-2092 "), EditionSpan(2091, 2092))
        self.assertEqual(str(EditionSpan(2091, 2093)), "2091-2093")
        for text in ("2091", "2091-91", "2092-2091", "2091-2097", "1800-1801"):
            with self.subTest(text=text), self.assertRaises(InvalidInputError):
                EditionSpan.parse(text)


if __name__ == "__main__":
    unittest.main()
