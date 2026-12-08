"""Turn a question into a safe full-text query, and pick quotes (pure).

User text never becomes FTS5 syntax: the question is tokenized here, and
each course code or word becomes one double-quoted FTS5 string, joined with
``OR``. Operators, column filters, prefixes, and parentheses typed by a
user are therefore plain text. Course codes ("CSC 130", "math30") are
searched as phrases. Common words are dropped; a question without any
searchable word is unsupported rather than matched against everything.
"""

import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Final

from academic_advisor.domain.passages import MATCH_CLOSE, MATCH_OPEN
from academic_advisor.services.evidence.views import EvidenceTopic

MAX_QUESTION_LENGTH: Final = 500
MAX_TERMS: Final = 12
MAX_TERM_LENGTH: Final = 40
MAX_QUOTE_LENGTH: Final = 400

STOPWORDS: Final = frozenset(
    [
        "a",
        "about",
        "above",
        "after",
        "again",
        "all",
        "also",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "done",
        "for",
        "from",
        "further",
        "get",
        "gets",
        "got",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "him",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "let",
        "me",
        "might",
        "more",
        "most",
        "must",
        "my",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "ours",
        "out",
        "over",
        "own",
        "please",
        "same",
        "she",
        "should",
        "so",
        "some",
        "such",
        "take",
        "taking",
        "than",
        "that",
        "the",
        "their",
        "theirs",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "took",
        "under",
        "until",
        "up",
        "very",
        "want",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "yours",
        "tell",
        "know",
        "need",
        "needs",
        "say",
        "said",
        "one",
    ]
)
#: Words that precede numbers without being a course subject ("units 3").
NOT_SUBJECTS: Final = frozenset(
    [
        "unit",
        "units",
        "area",
        "areas",
        "grade",
        "grades",
        "level",
        "levels",
        "year",
        "years",
        "semester",
        "semesters",
        "option",
        "options",
        "page",
        "step",
        "part",
        "section",
        "chapter",
        "week",
        "term",
        "terms",
        "score",
        "scores",
        "version",
        "edition",
        "class",
        "classes",
        "course",
        "courses",
        "credit",
        "credits",
        "number",
        "group",
        "groups",
        "plan",
        "top",
        "under",
        "over",
        "least",
        "most",
        "than",
        "about",
    ]
)
_CODE: Final = re.compile(
    r"(?<![0-9A-Za-z])([A-Za-z]{2,5})[ ]?-?[ ]?([0-9]{1,3}[A-Za-z]{0,2})(?![0-9A-Za-z])"
)
_WORD: Final = re.compile(r"[^\W_]+", re.UNICODE)
_SENTENCE_END: Final = re.compile(r"(?<=[.!?;])\s+")

_TOPIC_CUES: Final = {
    EvidenceTopic.TRANSFER_CREDIT: re.compile(
        r"\b(transfer\w*|articulat\w*|equivalen\w*|advanced placement|ap (?:exam|"
        r"credit|score)s?|ib (?:exam|credit)|clep|community college|assist)\b",
        re.IGNORECASE,
    ),
    EvidenceTopic.PLACEMENT: re.compile(
        r"\b(placement|place (?:me |out |into )?|placed|aleks|waive\w*|waiver|"
        r"challenge exam|credit by exam\w*|permission)\b",
        re.IGNORECASE,
    ),
    EvidenceTopic.DOUBLE_COUNTING: re.compile(
        r"\b(double[- ]?count\w*|count(?:s|ed)? (?:toward|towards|for) both|"
        r"overlap\w*|shar(?:e|ed|ing) (?:course|courses|units|credit)|"
        r"both (?:my )?major and (?:my )?minor)\b",
        re.IGNORECASE,
    ),
    EvidenceTopic.COURSE_SEQUENCE: re.compile(
        r"\b(start\w*|begin\w*|first (?:course|class|semester)|sequence\w*|"
        r"roadmap|order|next (?:course|class|semester)|take (?:first|next))\b",
        re.IGNORECASE,
    ),
}


def topic_cues(topic: EvidenceTopic) -> re.Pattern[str]:
    """The pattern that marks a question (or passage) as about ``topic``."""
    return _TOPIC_CUES[topic]


@dataclass(frozen=True, slots=True, kw_only=True)
class AnalyzedQuestion:
    #: The question trimmed and single-spaced.
    text: str
    #: Course codes as written in the catalog, e.g. ``CSC 130``.
    codes: tuple[str, ...]
    #: Other searchable words, lowercase.
    words: tuple[str, ...]
    topics: tuple[EvidenceTopic, ...]
    #: Why the question cannot be searched, if it cannot.
    problem: str | None

    @property
    def terms(self) -> tuple[str, ...]:
        return (*self.codes, *self.words)

    def match_expression(self) -> str:
        """An FTS5 expression of quoted strings joined by OR."""
        return " OR ".join(term_expression(term) for term in self.terms)

    def minimum_matches(self) -> int:
        """Terms a passage must match unless it matches an asked course code."""
        count = len(self.terms)
        if count <= 2:
            return 1
        if self.codes:
            return math.ceil(count / 2)
        return math.ceil(count / 3)


def term_expression(term: str) -> str:
    """One FTS5 string token (a phrase for a course code); quotes doubled."""
    return '"' + term.lower().replace('"', '""') + '"'


def clean_question(text: str) -> str:
    kept = "".join(
        " " if unicodedata.category(ch) in {"Cc", "Cf", "Zl", "Zp"} else ch
        for ch in text
    )
    return " ".join(kept.split())


def analyze(question: object) -> AnalyzedQuestion:
    """Validate and analyze a question; never raises for bad text."""
    if not isinstance(question, str):
        return _unsupported("", "The question must be text.")
    text = clean_question(question)
    if not text:
        return _unsupported(text, "The question is empty.")
    if len(text) > MAX_QUESTION_LENGTH:
        return _unsupported(
            text[:MAX_QUESTION_LENGTH],
            f"The question is longer than {MAX_QUESTION_LENGTH} characters.",
        )
    codes: list[str] = []
    remainder = text
    for match in _CODE.finditer(text):
        subject, number = match[1], match[2]
        if subject.lower() in STOPWORDS or subject.lower() in NOT_SUBJECTS:
            continue
        code = f"{subject.upper()} {number.upper()}"
        if code not in codes:
            codes.append(code)
        remainder = remainder.replace(match[0], " ")
    words: list[str] = []
    for token in _WORD.findall(remainder):
        word = token.lower()
        if (
            word in STOPWORDS
            or len(word) > MAX_TERM_LENGTH
            or (len(word) < 2 and not word.isdigit())
            or word in words
        ):
            continue
        words.append(word)
    codes = codes[:MAX_TERMS]
    words = words[: MAX_TERMS - len(codes)]
    if not codes and not words:
        return _unsupported(text, "The question has no searchable words.")
    topics = tuple(topic for topic, cue in _TOPIC_CUES.items() if cue.search(text))
    return AnalyzedQuestion(
        text=text, codes=tuple(codes), words=tuple(words), topics=topics, problem=None
    )


def _unsupported(text: str, problem: str) -> AnalyzedQuestion:
    return AnalyzedQuestion(text=text, codes=(), words=(), topics=(), problem=problem)


@dataclass(frozen=True, slots=True, kw_only=True)
class Quote:
    text: str
    start: int
    end: int


def strip_highlights(highlighted: str) -> tuple[str, list[tuple[int, int]]]:
    """The plain text and the [start, end) spans FTS5 marked as matches."""
    plain: list[str] = []
    spans: list[tuple[int, int]] = []
    position = 0
    start: int | None = None
    for character in highlighted:
        if character == MATCH_OPEN:
            start = position
        elif character == MATCH_CLOSE:
            if start is not None:
                spans.append((start, position))
            start = None
        else:
            plain.append(character)
            position += 1
    return "".join(plain), spans


def choose_quote(text: str, spans: list[tuple[int, int]]) -> Quote:
    """The line (or sentence of a long line) with the most matches."""
    candidates: list[tuple[int, int]] = []
    offset = 0
    for line in text.split("\n"):
        line_start, line_end = offset, offset + len(line)
        offset = line_end + 1
        if len(line) <= MAX_QUOTE_LENGTH:
            candidates.append((line_start, line_end))
            continue
        piece_start = line_start
        for sentence in _SENTENCE_END.split(line):
            position = text.find(sentence, piece_start, line_end)
            if position < 0 or not sentence:
                continue
            end = position + len(sentence)
            candidates.append((position, min(end, position + MAX_QUOTE_LENGTH)))
            piece_start = end
    if not candidates:
        end = min(len(text), MAX_QUOTE_LENGTH)
        return Quote(text=text[:end], start=0, end=end)

    def hits(candidate: tuple[int, int]) -> int:
        low, high = candidate
        return sum(1 for start, end in spans if start >= low and end <= high)

    best = max(candidates, key=lambda c: (hits(c), -c[0]))
    start, end = best
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return Quote(text=text[start:end], start=start, end=end)
