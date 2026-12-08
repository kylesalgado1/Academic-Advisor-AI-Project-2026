"""One-time confirmation tokens and idempotency keys.

A token is 32 random bytes in URL-safe base64 (43 characters). It is shown
once, in the preview; the server stores only its SHA-256 digest with the
proposal, so reading the database never yields a usable token. A token is
bound to its proposal, which records the student, the source, the change,
its expiry, and its single final decision.

An idempotency key is chosen by the client for each confirmation it sends
(8 to 128 letters, digits, ``.``, ``_``, ``:`` or ``-``). The action requests
that a confirmation creates carry keys derived from it, so sending the same
confirmation again with the same key finds them and writes nothing new.

A multi-course request (a batch) stores one proposal per change, keyed by
the batch id and position; only the first holds the token's digest. Its
confirmation derives one key prefix per change from the idempotency key.
"""

import hashlib
import re
import secrets
from typing import Final

from academic_advisor.domain import InvalidInputError, checks

#: Random bytes per token (256 bits).
TOKEN_BYTES: Final = 32
_TOKEN_TEXT: Final = re.compile(r"[A-Za-z0-9_-]{43}")
_KEY_TEXT: Final = re.compile(r"[A-Za-z0-9._:-]{8,128}")


def issue() -> tuple[str, str]:
    """A new token and its SHA-256 digest; store only the digest."""
    value = secrets.token_urlsafe(TOKEN_BYTES)
    return value, digest(value)


def digest(value: str) -> str:
    """The lowercase hexadecimal SHA-256 digest of a token."""
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def checked(value: object) -> str:
    """A well-formed token. The value is never repeated in an error."""
    if not isinstance(value, str) or _TOKEN_TEXT.fullmatch(value) is None:
        raise InvalidInputError(
            "The confirmation token is malformed; use the token of a preview.",
            field="confirmation_token",
            code="invalid_confirmation_token",
        )
    return value


def idempotency_key(value: object) -> str:
    """A client's idempotency key for one confirmation."""
    return checks.matches(
        value,
        _KEY_TEXT,
        field="idempotency_key",
        max_length=128,
        min_length=8,
        description="8 to 128 letters, digits, '.', '_', ':' or '-'",
    )


def proposal_key() -> str:
    """The idempotency key of a new proposal (random; a preview is repeatable)."""
    return f"preview-{secrets.token_hex(16)}"


def write_prefix(key: str) -> str:
    """The key prefix of the action requests a confirmation with ``key`` creates."""
    return "confirm-" + hashlib.sha256(key.encode("ascii")).hexdigest()[:40]


def write_key(key: str, part: int) -> str:
    """The key of the ``part``-th action request created by a confirmation."""
    return f"{write_prefix(key)}-{part}"


def batch_id() -> str:
    """A new id shared by the proposals of one multi-course request (random)."""
    return secrets.token_hex(8)


def batch_key(batch: str, item: int) -> str:
    """The idempotency key of the ``item``-th proposal of a multi-course request."""
    return f"batch-{batch}-{item}"


def item_prefix(key: str, item: int) -> str:
    """The key prefix of the requests a batch confirmation writes for one change.

    The first change uses the plain confirmation prefix, so a key that was
    already used for a single confirmation (or a batch) is recognized by
    the same lookup of :func:`write_key` ``(key, 1)``.
    """
    prefix = write_prefix(key)
    return prefix if item == 1 else f"{prefix}-i{item}"
