"""FastAPI application factory: the single ASGI entrypoint for the backend.

Run it through the launcher (``python -m academic_advisor``) or any ASGI server
using the factory reference ``academic_advisor.api.app:create_app``.

The API serves one local user and has no authentication, so it answers only
requests addressed to this machine (the ``Host`` header must name a loopback
address or the configured bind address, which defeats DNS rebinding) and
allows cross-origin browser requests only from the approved loopback
frontend origins (``ADVISOR_CORS_ORIGINS``). JSON request bodies need a JSON
``Content-Type``, so a plain cross-site form cannot submit one.

At startup the app checks, on a background thread, whether the optional
local AI advisor (Ollama and its configured models) is available and logs
the result in one line; a missing, stopped, or hanging Ollama never delays
or stops the API (``GET /api/v1/health/assistant`` reports it later).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Final

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict
from starlette.middleware.trustedhost import TrustedHostMiddleware

from academic_advisor import __version__
from academic_advisor.api import health
from academic_advisor.api.errors import install_error_handlers
from academic_advisor.api.routes import (
    advisor,
    catalog,
    commands,
    evidence,
    plans,
    roadmap,
    students,
)
from academic_advisor.assistant import (
    AssistantMonitor,
    budget_from_settings,
    chat_model_from_settings,
    embedder_from_settings,
)
from academic_advisor.config import Settings, load_settings
from academic_advisor.services.runtime import ServiceRuntime

API_V1_PREFIX: Final = "/api/v1"
DOCS_PATH: Final = "/docs"
#: The only methods the API uses; CORS preflights allow no others.
CORS_METHODS: Final = ("GET", "POST", "PUT", "DELETE")
CORS_HEADERS: Final = ("Accept", "Content-Type")
CORS_MAX_AGE_SECONDS: Final = 600

_DESCRIPTION: Final = """\
Local-first academic degree roadmap backend.

* Catalog facts come only from reviewed, published official sources; every
  fact carries a source citation (`provenance_id`), and missing or unreviewed
  rules are reported as such, never guessed.
* Academic history, prerequisite eligibility, and degree applicability are
  separate: statuses are derived on every read by deterministic engines.
* Every change is previewed first; course changes are confirmed with a
  one-time token, and every confirmation carries the previewed
  `progress_version` (stale previews are refused) and an `idempotency_key`
  (a repeated confirmation replays its outcome instead of applying twice).
* Errors share one format (`ErrorResponse`): 400 malformed, 404 not found,
  409 conflict with stored state, 422 invalid input, 503 database unavailable.
"""

_TAGS: Final = [
    {"name": "system", "description": "Liveness, readiness, and discovery."},
    {"name": "catalog", "description": "Published catalog data (read-only)."},
    {"name": "provenance", "description": "The official statements behind facts."},
    {"name": "students", "description": "Local student profiles."},
    {"name": "onboarding", "description": "Starting point, history, plan answers."},
    {"name": "plan", "description": "Major, catalog year, and optional minor."},
    {"name": "roadmap", "description": "The combined roadmap both views render."},
    {"name": "audit", "description": "Degree audit results and snapshots."},
    {
        "name": "evidence",
        "description": "Cited official catalog text (optional; never a decision).",
    },
    {
        "name": "advisor",
        "description": (
            "Optional explanations and uncommitted chat proposals (verified facts "
            "first; a local model only words them)."
        ),
    },
    {
        "name": "course commands",
        "description": "Preview, confirm, or cancel a course change (nodes and chat).",
    },
]


class ServiceIndex(BaseModel):
    """Discovery document served at ``/``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    service: str
    version: str
    health_url: str
    docs_url: str


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start the local AI advisor check in the background; never fail startup."""
    monitor: object = getattr(app.state, "assistant_monitor", None)
    if isinstance(monitor, AssistantMonitor):
        app.state.assistant_startup_check = monitor.check_in_background()
    yield


def create_app(
    settings: Settings | None = None, *, runtime: ServiceRuntime | None = None
) -> FastAPI:
    """Create a fully configured, independent application instance.

    ``settings`` default to the environment (:func:`load_settings`), and the
    services to the database at ``settings.database_path``, opened on first
    use; pass ``runtime`` to use another (tests).
    """
    settings = load_settings() if settings is None else settings
    runtime = (
        ServiceRuntime.for_path(settings.database_path) if runtime is None else runtime
    )
    app = FastAPI(
        title="Academic Advisor API",
        version=__version__,
        summary="Local-first academic degree roadmap backend.",
        description=_DESCRIPTION,
        docs_url=DOCS_PATH,
        openapi_tags=_TAGS,
        lifespan=_lifespan,
    )
    app.state.runtime = runtime
    app.state.settings = settings
    #: Optional local embedder for hybrid retrieval (None: lexical only).
    app.state.embedder = embedder_from_settings(settings)
    #: Optional local chat model for explanations and request interpretation
    #: (None: verified facts and catalog quotes only).
    app.state.chat_model = chat_model_from_settings(settings)
    app.state.advisor_budget = budget_from_settings(settings)
    #: Whether Ollama and its models can be used now (startup check, status).
    app.state.assistant_monitor = AssistantMonitor.from_settings(settings)
    install_error_handlers(app)
    app.include_router(health.router, prefix=API_V1_PREFIX)
    app.include_router(catalog.router, prefix=API_V1_PREFIX)
    app.include_router(students.router, prefix=API_V1_PREFIX)
    app.include_router(students.onboarding, prefix=API_V1_PREFIX)
    app.include_router(plans.router, prefix=API_V1_PREFIX)
    app.include_router(roadmap.router, prefix=API_V1_PREFIX)
    app.include_router(commands.router, prefix=API_V1_PREFIX)
    app.include_router(evidence.router, prefix=API_V1_PREFIX)
    app.include_router(advisor.router, prefix=API_V1_PREFIX)

    @app.get(
        "/",
        response_model=ServiceIndex,
        tags=["system"],
        summary="List the API's discovery links",
    )
    def read_index() -> ServiceIndex:
        return ServiceIndex(
            service=health.SERVICE_NAME,
            version=__version__,
            health_url=f"{API_V1_PREFIX}/health",
            docs_url=DOCS_PATH,
        )

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=list(CORS_METHODS),
            allow_headers=list(CORS_HEADERS),
            allow_credentials=False,
            max_age=CORS_MAX_AGE_SECONDS,
        )
    # Added last, so it runs first: requests to other host names never reach
    # the application.
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=list(settings.allowed_hosts),
        www_redirect=False,
    )
    return app
