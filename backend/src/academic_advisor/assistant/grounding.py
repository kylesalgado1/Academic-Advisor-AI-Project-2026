"""Checks a model-worded explanation against the verified facts it was given.

The local model answers with JSON: ``{"statements": [{"text": ..., "sources":
["F1", "S2"]}]}``. The answer is accepted only if every statement cites at
least one id that exists in the context (``F`` verified facts, ``U`` open
questions, ``S`` retrieved catalog passages), and no statement makes a
course-status claim that the deterministic engines do not support:

* a claim that a course is available, locked, completed, or counts must cite
  a verified fact (a catalog quote never decides eligibility or credit);
* the claim must agree with the course's roadmap state under the current
  plan or, for a previewed plan change, the proposed plan;
* a status claim about a course that is on neither roadmap is ungrounded.

Requirement wording ("CSC 20 must be completed") and conditional sentences
("once you complete ...") make no present claim; their courses must still be
known. Any problem rejects the whole answer: the caller then shows the
verified facts alone. Nothing here calls a model or reads the database.
"""

import json
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from academic_advisor.services.advisor import KnownCourse

MAX_STATEMENTS: Final = 6
MAX_STATEMENT_LENGTH: Final = 700
MAX_SOURCES: Final = 8
_SOURCE_ID: Final = re.compile(r"[FUS][0-9]{1,3}")
_THINK: Final = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE: Final = re.compile(r"^```(?:json)?\s*(?P<body>.*?)\s*```$", re.DOTALL)
#: Course codes as the catalog writes them (uppercase subject).
_CODE: Final = re.compile(r"\b([A-Z]{2,5})[ -]?([0-9]{1,3}[A-Z]{0,2})\b")
_SENTENCE: Final = re.compile(r"(?<=[.!?])\s+")
_CLAUSE: Final = re.compile(
    r"[;:,]|\b(?:because|since|but|while|whereas|although|though|however)\b",
    re.IGNORECASE,
)
_HYPOTHETICAL: Final = re.compile(
    r"\b(if|once|after|when|whenever|until|unless|as soon as|would|could|might|"
    r"will|should you)\b",
    re.IGNORECASE,
)
_REQUIREMENT: Final = re.compile(
    r"\b(must|need|needs|needed|require|requires|required|have to|has to|"
    r"should|to be|to have)\b",
    re.IGNORECASE,
)
_NEGATION: Final = re.compile(
    r"(\bnot\b|\bno longer\b|\bnever\b|n't\b|\bcannot\b|\bwithout\b|\byet to\b)",
    re.IGNORECASE,
)
_WINDOW: Final = 20


class Claim(StrEnum):
    AVAILABLE = "available"
    LOCKED = "locked"
    COMPLETED = "completed"
    COUNTS = "counts"


#: Checked in this order; matched text is masked before the next pattern,
#: so "not eligible" is one locked claim, not also a negated available one.
_CLAIMS: Final = (
    (
        Claim.LOCKED,
        re.compile(
            r"\b(locked|blocked|ineligible|not\s+(?:yet\s+)?eligible|"
            r"(?:cannot|can't|can\s+not|unable\s+to)\s+(?:yet\s+)?"
            r"(?:take|enroll|register))\b",
            re.IGNORECASE,
        ),
    ),
    (
        Claim.AVAILABLE,
        re.compile(
            r"\b(eligible|available|unlocked|open\s+to\s+you|ready\s+to\s+take|"
            r"(?:can|may)\s+(?:now\s+|already\s+)?(?:take|enroll|register))\b",
            re.IGNORECASE,
        ),
    ),
    (
        Claim.COMPLETED,
        re.compile(
            r"\b(completed|finished|passed|already\s+took|already\s+taken|"
            r"have\s+taken|has\s+been\s+taken)\b",
            re.IGNORECASE,
        ),
    ),
    (
        Claim.COUNTS,
        re.compile(
            r"\b(?:counts?|counted|counting)\s+(?:toward|towards|for|in)\b|"
            r"\bfulfills?\b|\bapplies\s+to\b",
            re.IGNORECASE,
        ),
    ),
)


class CheckProblem(StrEnum):
    EMPTY_OUTPUT = "empty_output"
    MALFORMED_OUTPUT = "malformed_output"
    INVALID_CITATION = "invalid_citation"
    UNCITED_STATEMENT = "uncited_statement"
    UNGROUNDED_CLAIM = "ungrounded_claim"
    CONTRADICTS_FACTS = "contradicts_facts"


@dataclass(frozen=True, slots=True, kw_only=True)
class Statement:
    """One accepted sentence or two of the model's wording, with its sources."""

    text: str
    #: Context ids it cites (``F``, ``U``, ``S``), in the model's order.
    sources: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckResult:
    statements: tuple[Statement, ...]
    problem: CheckProblem | None
    #: Why the answer was rejected (for display and logs; never model text).
    detail: str

    @property
    def accepted(self) -> bool:
        return self.problem is None


def _reject(problem: CheckProblem, detail: str) -> CheckResult:
    return CheckResult(statements=(), problem=problem, detail=detail)


def answer_document(content: str) -> object:
    """The JSON value of an answer, without think blocks or code fences."""
    text = _THINK.sub("", content).strip()
    fenced = _FENCE.match(text)
    if fenced is not None:
        text = fenced["body"].strip()
    if not text:
        return None
    try:
        document: object = json.loads(text)
    except ValueError:
        raise ValueError("not JSON") from None
    return document


def _statements(document: object) -> list[tuple[str, list[str]]] | CheckProblem:
    if not isinstance(document, dict):
        return CheckProblem.MALFORMED_OUTPUT
    raw = document.get("statements")
    if not isinstance(raw, list) or not raw or len(raw) > MAX_STATEMENTS:
        return CheckProblem.MALFORMED_OUTPUT
    found: list[tuple[str, list[str]]] = []
    for item in raw:
        if not isinstance(item, dict):
            return CheckProblem.MALFORMED_OUTPUT
        text = item.get("text")
        sources = item.get("sources")
        if not isinstance(text, str) or not isinstance(sources, list):
            return CheckProblem.MALFORMED_OUTPUT
        cleaned = " ".join(text.split())
        if not cleaned or len(cleaned) > MAX_STATEMENT_LENGTH:
            return CheckProblem.MALFORMED_OUTPUT
        if len(sources) > MAX_SOURCES or not all(isinstance(s, str) for s in sources):
            return CheckProblem.MALFORMED_OUTPUT
        found.append((cleaned, [str(s).strip().upper() for s in sources]))
    return found


def _codes(text: str) -> list[tuple[int, str]]:
    return [(m.start(), f"{m[1]} {m[2]}") for m in _CODE.finditer(text)]


def _negated(clause: str, start: int) -> bool:
    return _NEGATION.search(clause[max(0, start - _WINDOW) : start]) is not None


def _consistent(claim: Claim, negated: bool, course: KnownCourse) -> bool:
    statuses = course.statuses
    if claim is Claim.COMPLETED:
        return course.completed != negated
    wanted = claim.value
    if negated:
        return any(status != wanted for status in statuses) or not statuses
    return wanted in statuses


def _clause_claims(clause: str) -> list[tuple[int, Claim, bool]]:
    masked = clause
    claims: list[tuple[int, Claim, bool]] = []
    for claim, pattern in _CLAIMS:
        for match in pattern.finditer(masked):
            window = masked[max(0, match.start() - _WINDOW) : match.start()]
            if claim in (Claim.COMPLETED, Claim.AVAILABLE) and _REQUIREMENT.search(
                window
            ):
                continue
            negated = _negated(masked, match.start())
            claims.append((match.start(), claim, negated))
        masked = pattern.sub(lambda m: " " * len(m[0]), masked)
    return claims


def _check_statement(
    text: str,
    *,
    cites_fact: bool,
    known: Mapping[str, KnownCourse],
    subjects: Collection[str],
) -> tuple[CheckProblem, str] | None:
    previous: str | None = None
    for sentence in _SENTENCE.split(text):
        hypothetical = _HYPOTHETICAL.search(sentence) is not None
        clauses = _CLAUSE.split(sentence)
        for clause in clauses:
            codes = _codes(clause)
            for start, claim, negated in _clause_claims(clause):
                if not cites_fact:
                    return (
                        CheckProblem.UNCITED_STATEMENT,
                        f"A statement claims a course is {claim.value} without citing "
                        "a verified fact.",
                    )
                before = [code for at, code in codes if at < start]
                after = [code for at, code in codes if at >= start]
                target = (
                    before[-1]
                    if before
                    else after[0]
                    if after
                    else previous
                    if previous is not None
                    else next(iter(subjects))
                    if len(subjects) == 1
                    else None
                )
                if target is None:
                    continue
                course = known.get(target)
                if course is None:
                    return (
                        CheckProblem.UNGROUNDED_CLAIM,
                        f"A statement makes a status claim about {target}, which is "
                        "not on your roadmap.",
                    )
                if not hypothetical and not _consistent(claim, negated, course):
                    state = "not " if negated else ""
                    return (
                        CheckProblem.CONTRADICTS_FACTS,
                        f"A statement says {target} is {state}{claim.value}, which "
                        "the roadmap's verified status does not support.",
                    )
            for _, code in codes:
                previous = code
    return None


def check_answer(
    content: str,
    *,
    fact_keys: Collection[str],
    open_keys: Collection[str],
    source_keys: Collection[str],
    known: Mapping[str, KnownCourse],
    subjects: Collection[str] = (),
) -> CheckResult:
    """Accept the model's statements only if they are cited and grounded."""
    try:
        document = answer_document(content)
    except ValueError:
        return _reject(CheckProblem.MALFORMED_OUTPUT, "The answer is not JSON.")
    if document is None:
        return _reject(CheckProblem.EMPTY_OUTPUT, "The answer is empty.")
    parsed = _statements(document)
    if isinstance(parsed, CheckProblem):
        return _reject(parsed, "The answer does not have the expected statements.")
    valid = {*fact_keys, *open_keys, *source_keys}
    accepted: list[Statement] = []
    for text, sources in parsed:
        if not sources:
            return _reject(
                CheckProblem.UNCITED_STATEMENT, "A statement cites no source."
            )
        unknown = [s for s in sources if not _SOURCE_ID.fullmatch(s) or s not in valid]
        if unknown:
            return _reject(
                CheckProblem.INVALID_CITATION,
                "A statement cites a source that was not provided: "
                f"{', '.join(unknown[:3])}.",
            )
        problem = _check_statement(
            text,
            cites_fact=any(s in fact_keys for s in sources),
            known=known,
            subjects=subjects,
        )
        if problem is not None:
            return _reject(*problem)
        accepted.append(Statement(text=text, sources=tuple(dict.fromkeys(sources))))
    return CheckResult(statements=tuple(accepted), problem=None, detail="")
