"""Deterministic reading of a chat message: course codes, topic, and requests.

No model is involved. Course codes are only candidates until the catalog
confirms them; program names are matched against the titles the catalog
publishes (distinctive words only, so "Health" picks Health Science but
"Science" alone picks nothing). Explicit request phrases are recognized by
fixed patterns: "I completed CSC 15 and MATH 30" (several courses only as a
plain list of codes), "I am starting at MATH 31", "I placed into MATH 31",
"I have Python experience", "I have AP credit for CSC 15" (transfer and
exam credit, kept apart from completions), and "Add / change to / remove a
math minor". A question (ending in "?" or starting with a question word) is
never read as a request. These rules are the deterministic reader used when
the local model is off or unavailable; whatever reads a request, the server
validates it with the same services before anything is previewed.
"""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from typing import Final

from academic_advisor.domain import InvalidInputError
from academic_advisor.services.advisor.views import (
    CourseMention,
    Intent,
    IntentKind,
    Interpreter,
)

#: Longest chat message accepted (characters).
MAX_MESSAGE_LENGTH: Final = 500
MAX_CODES: Final = 5
_CODE: Final = re.compile(r"\b([A-Za-z]{2,5})[ \t-]?([0-9]{1,3}[A-Za-z]{0,2})\b")
_QUESTION_START: Final = re.compile(
    r"^(why|what|whats|what's|how|when|which|who|where|can|could|may|is|are|"
    r"am|was|were|do|does|did|should|would|will|has|have i|explain|tell|show)\b",
    re.IGNORECASE,
)
_SWITCH: Final = re.compile(
    r"\b(switch(?:ed|es|ing)?|chang(?:e|ed|es|ing)|mov(?:e|ed|es|ing)|"
    r"transfer(?:red|ring)? (?:in)?to)\b",
    re.IGNORECASE,
)
_MINOR: Final = re.compile(r"\bminors?\b", re.IGNORECASE)
_MAJOR: Final = re.compile(r"\bmajors?\b", re.IGNORECASE)
#: Words that never identify a program on their own.
_GENERIC: Final = frozenset(
    {
        "and",
        "arts",
        "bachelor",
        "ba",
        "bs",
        "concentration",
        "degree",
        "for",
        "in",
        "major",
        "minor",
        "of",
        "option",
        "program",
        "science",
        "sciences",
        "studies",
        "the",
        "with",
    }
)
_MIN_PREFIX: Final = 4

_END: Final = r"\s*[.!]*\s*$"
_I_HAVE: Final = r"i(?:'ve|\s+have)?\s+"
_COMPLETED: Final = re.compile(
    r"^(?:" + _I_HAVE + r"(?:already\s+)?(?:completed|finished|passed|took|"
    r"taken|done)|" + _I_HAVE + r"(?:already\s+)?(?:got|earned|received)\s+"
    r"credit\s+for|(?:please\s+)?mark)\s+(?P<course>.+?)"
    r"(?:\s+(?:as\s+)?(?:complete|completed|done|finished))?" + _END,
    re.IGNORECASE,
)
_PLANNED: Final = re.compile(
    r"^(?:i(?:'d|'m|\s+am|\s+would|'ll|\s+will)?\s*"
    r"(?:plan|want|like|intend|planning|going)\s+to\s+(?:start|begin)|"
    r"i(?:'m|\s+am)\s+(?:starting|beginning)|i(?:'ll|\s+will)\s+(?:start|begin)|"
    r"(?:please\s+)?start\s+me|"
    r"my\s+starting\s+(?:course|point|level)\s+(?:is|will\s+be))"
    r"\s+(?:at|with|in|from|on)?\s*(?P<course>.+?)" + _END,
    re.IGNORECASE,
)
_PLACEMENT: Final = (
    re.compile(
        r"^i\s*(?:was\s+|have\s+been\s+|'ve\s+been\s+)?(?:placed|tested)\s+"
        r"(?:in|into)\s+(?P<course>.+?)" + _END,
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:i\s+have\s+|i've\s+got\s+|i\s+got\s+)?(?:a\s+|my\s+)?placement\s+"
        r"(?:is\s+)?(?:in|into|for)\s+(?P<course>.+?)" + _END,
        re.IGNORECASE,
    ),
    re.compile(r"^my\s+placement\s+is\s+(?P<course>.+?)" + _END, re.IGNORECASE),
)
#: Transfer, AP, IB, or exam credit: never read as an institutional completion.
_CREDIT_WORDS: Final = re.compile(
    r"\b(?:ap|ib|clep|dsst|a-levels?|advanced\s+placement|transfer(?:red|ring)?|"
    r"community\s+college|junior\s+college|(?:another|other|a\s+different)\s+"
    r"(?:college|university|school)|dual\s+enrollment|exam\s+credit|"
    r"credit\s+by\s+exam)\b",
    re.IGNORECASE,
)
_CREDIT_CLAIM: Final = re.compile(
    r"^i(?:'ve|\s+have|\s+had)?\s*(?:already\s+)?(?:got|gotten|earned|received|"
    r"have|took|taken|completed|finished|passed|transferred|did|done)\b",
    re.IGNORECASE,
)
_CREDIT_CONTEXT: Final = re.compile(r"\b(?:credits?|exams?|units?)\b", re.IGNORECASE)
_CHANGE_MINOR: Final = (
    re.compile(
        r"^(?:please\s+)?(?:change|switch|swap|replace)\s+(?:my\s+|the\s+)?minor\s+"
        r"(?:to|with|for)\s+(?:a\s+|an\s+|the\s+)?(?P<minor>.+?)(?:\s+minor)?" + _END,
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:please\s+)?(?:change|switch)\s+to\s+(?:a\s+|an\s+|the\s+)?"
        r"(?P<minor>.+?)\s+minor" + _END,
        re.IGNORECASE,
    ),
)
_REMOVE_MINOR: Final = (
    re.compile(
        r"^(?:please\s+)?(?:remove|drop|delete|undeclare)\s+(?:my\s+|the\s+|a\s+)?"
        r"(?:(?P<minor>.+?)\s+)?minor" + _END,
        re.IGNORECASE,
    ),
    re.compile(
        r"^i\s+(?:don't|do\s+not|no\s+longer)\s+want\s+(?:a\s+|my\s+|the\s+)?"
        r"(?:(?P<minor>.+?)\s+)?minor(?:\s+any\s*more)?" + _END,
        re.IGNORECASE,
    ),
)
#: Separators of a plain list of course codes ("CSC 15, CSC 20 and MATH 30").
_LIST: Final = re.compile(
    r"\s*,\s*(?:and\s+|&\s*)?|\s+and\s+|\s*&\s*|\s+as\s+well\s+as\s+|\s+plus\s+",
    re.IGNORECASE,
)
_ONE_CODE: Final = re.compile(r"[A-Za-z]{2,5}[ \t-]?[0-9]{1,3}[A-Za-z]{0,2}")
_EXPERIENCE: Final = (
    re.compile(
        r"^i(?:'ve\s+got|'ve|\s+have|\s+got)\s+(?:some\s+|a\s+lot\s+of\s+|prior\s+)?"
        r"(?P<what>.+?)\s+experience" + _END,
        re.IGNORECASE,
    ),
    re.compile(
        r"^" + _I_HAVE + r"(?:some\s+|prior\s+)?experience\s+(?:with|in|using)"
        r"\s+(?P<what>.+?)" + _END,
        re.IGNORECASE,
    ),
)
_ADD_MINOR: Final = (
    re.compile(
        r"^(?:please\s+)?(?:add|declare|pick|choose|select|i\s+want\s+(?:to\s+add\s+)?)"
        r"\s+(?:a\s+|an\s+|the\s+|my\s+)?(?P<minor>.+?)\s+minor" + _END,
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:please\s+)?(?:add|declare|i\s+want(?:\s+to\s+add)?)\s+(?:a\s+|the\s+)?"
        r"minor\s+in\s+(?P<minor>.+?)" + _END,
        re.IGNORECASE,
    ),
)
#: Words that are never a name on their own.
_NOT_NAMES: Final = frozenset({"a", "an", "the", "my", "some", "it", "this", "that"})
_MAX_NAME: Final = 120


def normalize_message(message: object) -> str:
    """The message trimmed and single-spaced; refused when empty or too long."""
    if not isinstance(message, str):
        raise InvalidInputError("message must be text.", field="message")
    text = " ".join(unicodedata.normalize("NFKC", message).split())
    if not text:
        raise InvalidInputError(
            "Type a question or a request.", field="message", code="message_empty"
        )
    if len(text) > MAX_MESSAGE_LENGTH:
        raise InvalidInputError(
            f"Keep the message under {MAX_MESSAGE_LENGTH} characters.",
            field="message",
            code="message_too_long",
        )
    return text


def is_question(text: str) -> bool:
    return text.rstrip().endswith("?") or _QUESTION_START.match(text) is not None


def code_candidates(text: str) -> tuple[str, ...]:
    """Possible course codes, in order, each once (``csc15`` -> ``CSC 15``)."""
    found: list[str] = []
    for match in _CODE.finditer(text):
        code = f"{match[1].upper()} {match[2].upper()}"
        if code not in found:
            found.append(code)
        if len(found) == MAX_CODES:
            break
    return tuple(found)


def mentions_switch(text: str) -> bool:
    return _SWITCH.search(text) is not None


def mentions_minor(text: str) -> bool:
    return _MINOR.search(text) is not None


def mentions_major(text: str) -> bool:
    return _MAJOR.search(text) is not None


def words(text: str) -> tuple[str, ...]:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return tuple("".join(c if c.isalnum() else " " for c in folded).split())


def distinctive_words(titles: Sequence[str]) -> list[frozenset[str]]:
    """Each title's words that identify it among ``titles``.

    Generic words (degree, science, minor, ...) and words every title shares
    never identify a program.
    """
    sets = [frozenset(w for w in words(t) if len(w) >= 3) for t in titles]
    shared = frozenset.intersection(*sets) if len(sets) > 1 else frozenset[str]()
    return [
        frozenset(w for w in s if w not in _GENERIC and w not in shared) for s in sets
    ]


def _matches(word: str, title_word: str) -> bool:
    if word == title_word:
        return True
    return len(word) >= _MIN_PREFIX and title_word.startswith(word)


def match_titles(text: str, titles: Sequence[str]) -> list[int]:
    """Indexes of the titles whose distinctive words the text names, best first."""
    asked = [w for w in words(text) if w not in _GENERIC]
    scores: list[tuple[int, int]] = []
    for index, distinctive in enumerate(distinctive_words(titles)):
        score = sum(1 for w in distinctive if any(_matches(a, w) for a in asked))
        if score:
            scores.append((score, index))
    if not scores:
        return []
    best = max(score for score, _ in scores)
    return [index for score, index in scores if score == best]


def _name(value: str) -> str | None:
    cleaned = " ".join(value.strip(" .!,;:'\"").split())
    if not cleaned or len(cleaned) > _MAX_NAME or cleaned.casefold() in _NOT_NAMES:
        return None
    return cleaned


def course_mentions(value: str) -> tuple[CourseMention, ...] | None:
    """The courses a request names, or None when the rules cannot tell.

    One code (other words around it are ignored: "CSC 15 last spring"), a
    plain list of codes ("CSC 15, CSC 20 and MATH 30"), or one title. A
    list that mixes codes with other words is left to the model (it could
    be a title containing "and", or "CSC 15 but not MATH 30").
    """
    named = _name(value)
    if named is None:
        return None
    parts = [part for part in _LIST.split(named) if part.strip(" .")]
    codes = [code_candidates(part) for part in parts]
    if len(parts) > 1 and any(codes):
        if not all(
            len(found) == 1 and _ONE_CODE.fullmatch(part.strip(" .")) is not None
            for part, found in zip(parts, codes, strict=True)
        ):
            return None
        return tuple(CourseMention(code=found[0]) for found in codes)
    found = code_candidates(named)
    if len(found) > 1:
        return None
    if found:
        return (CourseMention(code=found[0]),)
    return (CourseMention(title=named),)


def _course_intent(kind: IntentKind, value: str) -> Intent | None:
    mentions = course_mentions(value)
    if mentions is None:
        return None
    return Intent(kind=kind, interpreted_by=Interpreter.RULES, courses=mentions)


def is_credit_claim(text: str) -> bool:
    """A first-person statement about transfer, AP, IB, or exam credit.

    It needs a claim verb ("I have", "I took", "I transferred", ...), a word
    of another institution or exam, and a course code or the words credit,
    exam, or units, so "I transferred into Health Science" is not one.
    """
    return (
        _CREDIT_CLAIM.match(text) is not None
        and _CREDIT_WORDS.search(text) is not None
        and (bool(code_candidates(text)) or _CREDIT_CONTEXT.search(text) is not None)
    )


def _minor_intent(text: str) -> Intent | None:
    for kind, patterns in (
        (IntentKind.REMOVE_MINOR, _REMOVE_MINOR),
        (IntentKind.CHANGE_MINOR, _CHANGE_MINOR),
        (IntentKind.ADD_MINOR, _ADD_MINOR),
    ):
        for pattern in patterns:
            match = pattern.match(text)
            if match is None:
                continue
            raw = match["minor"]
            minor = None if raw is None else _name(raw)
            if minor is None and kind is not IntentKind.REMOVE_MINOR:
                continue
            return Intent(kind=kind, interpreted_by=Interpreter.RULES, minor=minor)
    return None


def parse_intent(text: str) -> Intent | None:
    """A request recognized by fixed phrase rules, or None (questions included)."""
    if is_question(text):
        return None
    minor = _minor_intent(text)
    if minor is not None:
        return minor
    if is_credit_claim(text):
        return Intent(
            kind=IntentKind.REPORT_CREDIT,
            interpreted_by=Interpreter.RULES,
            courses=tuple(CourseMention(code=code) for code in code_candidates(text)),
        )
    for pattern in _PLACEMENT:
        match = pattern.match(text)
        if match is not None:
            return _course_intent(IntentKind.RECORD_PLACEMENT, match["course"])
    match = _PLANNED.match(text)
    if match is not None:
        return _course_intent(IntentKind.RECORD_PLANNED, match["course"])
    for pattern in _EXPERIENCE:
        match = pattern.match(text)
        if match is not None:
            experience = _name(match["what"])
            if experience is not None:
                return Intent(
                    kind=IntentKind.RECORD_EXPERIENCE,
                    interpreted_by=Interpreter.RULES,
                    experience=experience,
                )
    match = _COMPLETED.match(text)
    if match is not None:
        return _course_intent(IntentKind.MARK_COMPLETED, match["course"])
    return None


def joined(items: Iterable[str], *, limit: int = 8) -> str:
    """``A, B, and C`` (at most ``limit`` items, then "and N more")."""
    values = list(items)
    shown = values[:limit]
    rest = len(values) - len(shown)
    if rest:
        shown.append(f"{rest} more")
    if len(shown) <= 2:
        return " and ".join(shown)
    return ", ".join(shown[:-1]) + f", and {shown[-1]}"
