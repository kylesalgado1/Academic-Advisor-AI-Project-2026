"""Liveness and readiness endpoints for the frontend and local tooling.

``GET /api/v1/health`` says only that the API process is serving requests.
``GET /api/v1/health/ready`` also checks the database (created, migrated,
usable) and reports how much catalog data is published: no published
catalog edition is an honest empty state, not a failure.
``GET /api/v1/health/assistant`` reports whether the optional local AI
advisor (Ollama and its models) can be used; an unavailable advisor is an
honest state of an optional feature, never an error of the API.
"""

from typing import Annotated, Final, Literal

from fastapi import APIRouter, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict

from academic_advisor import __version__
from academic_advisor.api.dependencies import Runtime
from academic_advisor.api.schemas.assistant import AssistantStatusResponse
from academic_advisor.api.schemas.base import project
from academic_advisor.assistant import AssistantMonitor
from academic_advisor.services.runtime import FailureKind

SERVICE_NAME: Final = "academic-advisor-api"
API_VERSION: Final = "v1"

router = APIRouter(tags=["system"])


class HealthResponse(BaseModel):
    """Liveness report for the API process.

    A healthy response only means the API process is serving requests. It does
    not imply that any catalog edition, program, or requirement has been
    published.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["ok"]
    service: str
    version: str
    api_version: str


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Report that the API process is running",
)
def read_health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        service=SERVICE_NAME,
        version=__version__,
        api_version=API_VERSION,
    )


DATABASE_READY_MESSAGE: Final = "The database is created, migrated, and usable."
CATALOG_EMPTY_MESSAGE: Final = (
    "No catalog edition has been published yet, so no catalog year, program, or "
    "course can be chosen. Catalog data enters only through the reviewed "
    "publication of official sources."
)
CATALOG_PUBLISHED_MESSAGE: Final = "Published catalog data is available."


class DatabaseReadiness(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["ready"] | FailureKind
    message: str
    #: Whether retrying later may help without anyone acting (None when ready).
    retryable: bool | None


class CatalogReadiness(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["published", "empty", "unknown"]
    message: str
    universities: int
    published_catalog_editions: int


class ReadinessResponse(BaseModel):
    """Whether the API can serve student and catalog requests now."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["ready", "unavailable"]
    database: DatabaseReadiness
    catalog: CatalogReadiness


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    summary="Report whether the database and catalog data are ready",
    description=(
        "200 when the database is usable (also when no catalog is published "
        "yet: `catalog.status` is `empty`), 503 with the reason when it is not."
    ),
    responses={503: {"model": ReadinessResponse, "description": "Not ready."}},
)
def read_readiness(runtime: Runtime, response: Response) -> ReadinessResponse:
    readiness = runtime.readiness()
    failure = readiness.failure
    if failure is not None:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(
            status="unavailable",
            database=DatabaseReadiness(
                status=failure.kind,
                message=failure.message,
                retryable=failure.retryable,
            ),
            catalog=CatalogReadiness(
                status="unknown",
                message="Catalog data cannot be read until the database is ready.",
                universities=0,
                published_catalog_editions=0,
            ),
        )
    published = readiness.published_catalog_editions
    return ReadinessResponse(
        status="ready",
        database=DatabaseReadiness(
            status="ready", message=DATABASE_READY_MESSAGE, retryable=None
        ),
        catalog=CatalogReadiness(
            status="published" if published else "empty",
            message=CATALOG_PUBLISHED_MESSAGE if published else CATALOG_EMPTY_MESSAGE,
            universities=readiness.universities,
            published_catalog_editions=published,
        ),
    )


def assistant_monitor_of(request: Request) -> AssistantMonitor:
    """The app's monitor of the local AI advisor (tests replace it)."""
    monitor: object = getattr(request.app.state, "assistant_monitor", None)
    if not isinstance(monitor, AssistantMonitor):
        raise TypeError("app.state.assistant_monitor must be an AssistantMonitor.")
    return monitor


@router.get(
    "/health/assistant",
    response_model=AssistantStatusResponse,
    summary="Report whether the optional local AI advisor is available",
    description=(
        "Asks the local Ollama service (loopback only) for its version and "
        "installed models, within a short time limit; no model is loaded or "
        "downloaded. `state` is `available` (the chat model can word answers "
        "and read requests), `unavailable` (`ollama` and `chat_model` say why: "
        "not installed, not running, timeout, error, or the model not "
        "installed), or `off`. Always 200: the roadmap, onboarding, course and "
        "plan changes, and verified answers never need the advisor. The answer "
        "is reused for a few seconds unless `refresh` is true."
    ),
)
def read_assistant_status(
    request: Request,
    refresh: Annotated[
        bool, Query(description="Check again now instead of reusing the last answer.")
    ] = False,
) -> AssistantStatusResponse:
    monitor = assistant_monitor_of(request)
    return project(AssistantStatusResponse, monitor.status(refresh=refresh))
