"""Availability of the optional local AI advisor (Ollama), for the UI.

``state`` says whether the local chat model can word explanations and read
chat requests now (``available``), cannot (``unavailable``: ``ollama`` and
``chat_model`` say why), or is switched off (``off``). ``message`` is one
plain-language sentence with the reason and the fix. Nothing else depends on
it: the roadmap, onboarding, course and plan changes, verified answers, and
keyword catalog search work in every state.
"""

from pydantic import AwareDatetime, Field

from academic_advisor.api.schemas.base import ResponseModel
from academic_advisor.assistant import AssistantState, ModelState, OllamaState


class ModelCheckModel(ResponseModel):
    name: str = Field(description="The configured Ollama model name.")
    state: ModelState
    pull_command: str = Field(
        description="The command that installs it (never run by the application)."
    )


class AssistantStatusResponse(ResponseModel):
    """Whether the optional local AI advisor can be used, and why not."""

    state: AssistantState
    message: str = Field(description="What is available, or why not and the fix.")
    base_url: str = Field(description="The local Ollama address that was checked.")
    ollama: OllamaState
    version: str | None = Field(description="Ollama's version, when it answered.")
    detail: str | None = Field(
        description="The failure as reported by the client (null when it answered)."
    )
    chat_model: ModelCheckModel
    embedding_model: ModelCheckModel
    checked_at: AwareDatetime
