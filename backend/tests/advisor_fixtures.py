"""Test doubles for the optional advisor: a scripted local chat model.

:class:`FakeChat` stands in for the Ollama chat model: it returns scripted
answers (or raises scripted :class:`OllamaError` failures) and records every
request. No model, network, or hosted service is involved. ``closed_port``
gives a loopback port nothing listens on, to exercise the real HTTP client
against an Ollama that is not running.
"""

import json
import socket
from collections.abc import Mapping, Sequence
from typing import Final

from academic_advisor.assistant import ChatMessage, ChatReply, OllamaError

FAKE_CHAT_MODEL: Final = "synthetic-chat:latest"

type Scripted = ChatReply | OllamaError | str


def statements(*items: tuple[str, Sequence[str]]) -> str:
    """A model answer in the expected JSON form."""
    return json.dumps(
        {"statements": [{"text": text, "sources": list(src)} for text, src in items]}
    )


class FakeChat:
    """A scripted chat model; an unscripted call fails the test loudly."""

    def __init__(self, *replies: Scripted, name: str = FAKE_CHAT_MODEL) -> None:
        self._replies = list(replies)
        self._name = name
        self.calls: list[tuple[tuple[ChatMessage, ...], Mapping[str, object]]] = []

    @property
    def name(self) -> str:
        return self._name

    def complete(
        self, messages: Sequence[ChatMessage], *, schema: Mapping[str, object]
    ) -> ChatReply:
        self.calls.append((tuple(messages), schema))
        if not self._replies:
            raise AssertionError("FakeChat was asked more often than scripted.")
        reply = self._replies.pop(0)
        if isinstance(reply, OllamaError):
            raise reply
        if isinstance(reply, str):
            return ChatReply(model=self._name, content=reply, done_reason="stop")
        return reply

    def context(self, call: int = 0) -> dict[str, object]:
        """The JSON context sent as the user message of a call."""
        messages, _ = self.calls[call]
        document: dict[str, object] = json.loads(messages[-1].content)
        return document


def closed_port() -> int:
    """A loopback port with no listener (bound, then released)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
    return port
