"""Start the backend API server: ``python -m academic_advisor [--reload]``.

Settings come from the environment, optionally seeded from ``./.env`` (or the
file given with ``--env-file``). Variables already set in the environment take
precedence over file values. Exit status 2 signals a configuration error.

The application's own log lines (``academic_advisor.*``, for example the
startup check of the optional local AI advisor) are printed like Uvicorn's,
at the configured ``ADVISOR_LOG_LEVEL``.
"""

import argparse
import copy
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

import uvicorn
from uvicorn.config import LOG_LEVELS, LOGGING_CONFIG

from academic_advisor.config import (
    LogLevel,
    SettingsError,
    load_settings,
    read_env_file,
)

APP_FACTORY: Final = "academic_advisor.api.app:create_app"
DEFAULT_ENV_FILE: Final = Path(".env")
PACKAGE_DIR: Final = Path(__file__).resolve().parent
EXIT_CONFIG_ERROR: Final = 2
#: The root logger of the application's own messages.
APP_LOGGER: Final = "academic_advisor"


def log_config(level: LogLevel) -> dict[str, Any]:
    """Uvicorn's logging configuration plus the application's loggers."""
    config: dict[str, Any] = copy.deepcopy(LOGGING_CONFIG)
    config["loggers"][APP_LOGGER] = {
        "handlers": ["default"],
        "level": LOG_LEVELS[level],
        "propagate": False,
    }
    return config


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m academic_advisor",
        description="Run the Academic Advisor backend API (FastAPI on Uvicorn).",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="restart when backend source files change (development only)",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=None,
        metavar="PATH",
        help=(
            "read settings from PATH instead of ./.env; variables already set "
            "in the environment take precedence"
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    env_file: Path | None = args.env_file
    reload: bool = args.reload
    try:
        if env_file is not None:
            file_values = read_env_file(env_file)
        elif DEFAULT_ENV_FILE.is_file():
            file_values = read_env_file(DEFAULT_ENV_FILE)
        else:
            file_values = {}
        # Exported into the process environment so that Uvicorn's reload
        # worker processes resolve exactly the same configuration.
        for key, value in file_values.items():
            os.environ.setdefault(key, value)
        settings = load_settings(os.environ)
    except SettingsError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG_ERROR

    uvicorn.run(
        APP_FACTORY,
        factory=True,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        log_config=log_config(settings.log_level),
        reload=reload,
        reload_dirs=[str(PACKAGE_DIR)] if reload else None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
