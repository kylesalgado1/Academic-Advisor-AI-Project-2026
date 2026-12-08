"""Optional local assistant infrastructure (Ollama only, never hosted models).

Retrieval of cited catalog text: :class:`EvidenceRetriever` searches the
passage index through ``services.evidence`` and, when switched on and
available, fuses SQLite FTS5 ranking with local embeddings from Ollama
(``OLLAMA_EMBED_MODEL``); otherwise it falls back to FTS5 alone and says why.

Explanations and chat proposals: :class:`Advisor` answers a chat message
with verified facts (``services.advisor``), cited passages, and, when the
local chat model (``OLLAMA_CHAT_MODEL``) answers in time with statements that
pass :func:`check_answer`, its wording; a request becomes an uncommitted,
deterministically validated proposal. Nothing here decides eligibility,
degree progress, or course status, writes student data, or changes catalog
rules.

Availability: :class:`AssistantMonitor` checks, cheaply and within a short
time limit, whether Ollama answers and has the configured chat and embedding
models (:func:`check_assistant`; the API's ``/health/assistant`` and the
server's startup log line), and :func:`run_smoke` is the operator's
end-to-end smoke test of the local setup. Neither downloads a model.
Operator commands: ``python -m academic_advisor.assistant --help``.
"""

from academic_advisor.assistant.advisor import (
    ANSWER_SCHEMA,
    Advisor,
    AdvisorReply,
    Budget,
    ChatModel,
    Explanation,
    ExplanationSource,
    NarrativeStatus,
    OllamaChatModel,
    ReplyKind,
    RetrievalSummary,
    budget_from_settings,
    chat_model_from_settings,
    narrative_message,
)
from academic_advisor.assistant.embeddings import (
    INPUT_FORMAT,
    Embedder,
    EmbeddingIndexer,
    EmbeddingRun,
    ModelIdentity,
    OllamaEmbedder,
)
from academic_advisor.assistant.grounding import (
    CheckProblem,
    CheckResult,
    Statement,
    check_answer,
)
from academic_advisor.assistant.ollama import (
    ChatMessage,
    ChatReply,
    Embeddings,
    OllamaClient,
    OllamaError,
    OllamaErrorKind,
    OllamaModel,
    OllamaRequest,
    OllamaResponse,
    OllamaTransport,
    UrllibTransport,
)
from academic_advisor.assistant.requests import (
    INTENT_SCHEMA,
    Interpretation,
    ModelReading,
    interpret_request,
    read_model_intent,
)
from academic_advisor.assistant.retrieval import EvidenceRetriever
from academic_advisor.assistant.smoke import (
    SmokeConfig,
    SmokeOutcome,
    SmokeReport,
    SmokeStep,
    run_smoke,
)
from academic_advisor.assistant.status import (
    AssistantMonitor,
    AssistantState,
    AssistantStatus,
    ModelCheck,
    ModelState,
    OllamaState,
    check_assistant,
)
from academic_advisor.config import Settings


def embedder_from_settings(
    settings: Settings, *, transport: OllamaTransport | None = None
) -> OllamaEmbedder | None:
    """The configured local embedder, or None when embeddings are off."""
    if settings.retrieval_embeddings == "off":
        return None
    client = OllamaClient(
        settings.ollama_base_url,
        timeout_seconds=settings.ollama_embed_timeout_seconds,
        transport=transport,
    )
    return OllamaEmbedder(client, settings.ollama_embed_model)


__all__ = [
    "ANSWER_SCHEMA",
    "INPUT_FORMAT",
    "INTENT_SCHEMA",
    "Advisor",
    "AdvisorReply",
    "AssistantMonitor",
    "AssistantState",
    "AssistantStatus",
    "Budget",
    "ChatMessage",
    "ChatModel",
    "ChatReply",
    "CheckProblem",
    "CheckResult",
    "Embedder",
    "EmbeddingIndexer",
    "EmbeddingRun",
    "Embeddings",
    "EvidenceRetriever",
    "Explanation",
    "ExplanationSource",
    "Interpretation",
    "ModelCheck",
    "ModelIdentity",
    "ModelReading",
    "ModelState",
    "NarrativeStatus",
    "OllamaChatModel",
    "OllamaClient",
    "OllamaEmbedder",
    "OllamaError",
    "OllamaErrorKind",
    "OllamaModel",
    "OllamaRequest",
    "OllamaResponse",
    "OllamaState",
    "OllamaTransport",
    "ReplyKind",
    "RetrievalSummary",
    "SmokeConfig",
    "SmokeOutcome",
    "SmokeReport",
    "SmokeStep",
    "Statement",
    "UrllibTransport",
    "budget_from_settings",
    "chat_model_from_settings",
    "check_answer",
    "check_assistant",
    "embedder_from_settings",
    "interpret_request",
    "narrative_message",
    "read_model_intent",
    "run_smoke",
]
