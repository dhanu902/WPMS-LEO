"""
Application configuration.

Design rules
------------
* Importing this module never touches the private environment file.
  The file is only loaded when a *development* or *production* configuration
  is instantiated (``get_config()`` / ``create_app()`` / Alembic).
* The ``testing`` configuration is fully self-contained: it never reads the
  private file and uses an isolated, test-only SECRET_KEY and an in-memory
  SQLite database.
* Unknown environment names raise ``ValueError`` — there is no silent
  fallback to development.
* Secret values are never included in exception messages or logs.
"""
from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path
from typing import Dict, Type, Union

from dotenv import load_dotenv
from sqlalchemy.engine import URL

VALID_ENVIRONMENTS = ("development", "testing", "production")
DEFAULT_ENVIRONMENT = "development"

MIN_SECRET_KEY_LENGTH = 32


def private_env_file() -> Path:
    """Location of the private (out-of-repository) environment file.

    Resolved at call time (not import time) so tests can point ``HOME``
    at a temporary directory.
    """
    return Path.home() / "Documents" / "Private" / "WPMS-LEO" / "backend.env"


def load_private_env() -> Path:
    """Load the private environment file, or raise a clear error if missing.

    The file's contents are never printed or logged.
    """
    path = private_env_file()
    if not path.is_file():
        raise FileNotFoundError(
            f"Private environment file not found: {path}\n"
            "Development and production configurations require this file. "
            "Create it with the required variables (SECRET_KEY, DB_HOST, DB_PORT, "
            "DB_NAME, DB_USER, DB_PASSWORD) — see backend/.env.example for names."
        )
    load_dotenv(dotenv_path=path, override=True)
    return path


# ---------------------------------------------------------------------------
# Environment selection
# ---------------------------------------------------------------------------

def resolve_environment(name: str | None = None) -> str:
    """Return a validated environment name.

    ``name`` falls back to the ``FLASK_ENV`` variable, then to
    ``development`` only when nothing is set at all. Any value that is set
    but not recognised raises ``ValueError`` (no silent fallback).
    """
    if name is None:
        name = os.getenv("FLASK_ENV") or DEFAULT_ENVIRONMENT
    normalised = str(name).strip().lower()
    if normalised not in VALID_ENVIRONMENTS:
        raise ValueError(
            f"Unknown environment {name!r}. "
            f"Valid environments are: {', '.join(VALID_ENVIRONMENTS)}."
        )
    return normalised


# ---------------------------------------------------------------------------
# SECRET_KEY validation
# ---------------------------------------------------------------------------

# Known-insecure placeholder values. Used for comparison only; never printed.
_KNOWN_INSECURE_SECRET_KEYS: frozenset[str] = frozenset({
    "dev-wpms-secret-key-change-in-prod",
    "change-this-in-production-to-a-secure-random-secret",
    "test-only-wpms-leo-ci-key-not-for-production-use",
})


def validate_secret_key(key: str | None, *, is_testing: bool = False) -> None:
    """Raise ``ValueError`` if *key* is missing, a known placeholder, or
    shorter than ``MIN_SECRET_KEY_LENGTH`` characters.

    ``is_testing=True`` skips validation (the testing configuration supplies
    its own isolated key). The key value is never included in the message.
    """
    if is_testing:
        return
    problem = None
    if not key or not key.strip():
        problem = "is missing"
    elif key in _KNOWN_INSECURE_SECRET_KEYS:
        problem = "is set to a known-insecure placeholder value"
    elif len(key) < MIN_SECRET_KEY_LENGTH:
        problem = f"is shorter than {MIN_SECRET_KEY_LENGTH} characters"
    if problem:
        raise ValueError(
            f"SECRET_KEY {problem}.\n"
            "Generate a strong random key with:\n"
            "    python -c \"import secrets; print(secrets.token_hex(32))\"\n"
            "and set SECRET_KEY in ~/Documents/Private/WPMS-LEO/backend.env."
        )


def build_database_url() -> Union[str, URL]:
    """Database URL from DATABASE_URL, or assembled from DB_* variables."""
    explicit = os.getenv("DATABASE_URL")
    if explicit:
        return explicit
    return URL.create(
        drivername="mysql+pymysql",
        username=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "3306")),
        database=os.getenv("DB_NAME", "wpms_db"),
        query={"charset": "utf8mb4"},
    )


def get_database_url(env_name: str | None = None) -> Union[str, URL]:
    """Database URL for *env_name* — used by Alembic so migrations always
    target the same database as the application."""
    env = resolve_environment(env_name)
    if env == "testing":
        return TestingConfig.TEST_DATABASE_URI
    load_private_env()
    return build_database_url()


# ---------------------------------------------------------------------------
# Configuration classes
#
# Environment-dependent values are read in __init__, so nothing is loaded
# until a configuration object is actually created.
# app.config.from_object(<instance>) picks up instance attributes.
# ---------------------------------------------------------------------------

class Config:
    DEBUG = False
    TESTING = False
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 1800,
        "pool_size": 10,
        "max_overflow": 20,
    }

    # -- Session cookie ----------------------------------------------------
    # Flask's default session is a *signed client-side cookie* (not
    # server-side storage). SECRET_KEY signs it; these control Set-Cookie.
    SESSION_COOKIE_NAME = "wpms_session"
    SESSION_COOKIE_HTTPONLY = True        # not readable from JavaScript
    SESSION_COOKIE_SAMESITE = "Lax"       # not sent on cross-site sub-requests
    SESSION_COOKIE_SECURE = False         # overridden to True in production
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    # -- Flask-Login: "remember me" is never used (login_user(remember=False));
    # these only harden the cookie if it were ever enabled.
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"

    # -- CSRF (Flask-WTF) ---------------------------------------------------
    WTF_CSRF_ENABLED = True
    WTF_CSRF_HEADERS = ["X-CSRFToken", "X-CSRF-Token"]
    # Token lives as long as the session (the session already expires).
    WTF_CSRF_TIME_LIMIT = None
    WTF_CSRF_SSL_STRICT = True

    # -- Rate limiting (Flask-Limiter) ---------------------------------------
    # In-memory storage is per-process; use Redis/Memcached when running
    # several worker processes in production.
    RATELIMIT_ENABLED = True
    RATELIMIT_HEADERS_ENABLED = True
    LOGIN_RATE_LIMIT_PER_USERNAME = "5 per 15 minutes"   # failed attempts
    LOGIN_RATE_LIMIT_PER_IP = "20 per 15 minutes"        # failed attempts

    REQUIRES_PRIVATE_ENV = True

    def __init__(self) -> None:
        if self.REQUIRES_PRIVATE_ENV:
            load_private_env()
        self.SECRET_KEY = os.getenv("SECRET_KEY", "")
        validate_secret_key(self.SECRET_KEY)
        self.SQLALCHEMY_DATABASE_URI = build_database_url()
        self.CORS_ORIGIN = os.getenv("CORS_ORIGIN", "http://localhost:5173")
        self.RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")


class DevelopmentConfig(Config):
    DEBUG = True
    # SESSION_COOKIE_SECURE stays False: local development runs over HTTP.


class ProductionConfig(Config):
    DEBUG = False
    # Production runs behind HTTPS: never send the session cookie over HTTP.
    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True


class TestingConfig(Config):
    """Isolated configuration for the automated test suite.

    Never reads the private environment file. Security features (CSRF,
    rate limiting, authentication) stay ENABLED so tests exercise them.
    """
    __test__ = False  # not a pytest test class despite the name
    DEBUG = False
    TESTING = True
    REQUIRES_PRIVATE_ENV = False

    TEST_SECRET_KEY = "test-only-wpms-leo-ci-key-not-for-production-use"
    TEST_DATABASE_URI = "sqlite://"
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    def __init__(self) -> None:  # noqa: D107 - deliberately does not call super()
        self.SECRET_KEY = self.TEST_SECRET_KEY
        self.SQLALCHEMY_DATABASE_URI = self.TEST_DATABASE_URI
        self.CORS_ORIGIN = "http://localhost:5173"
        self.RATELIMIT_STORAGE_URI = "memory://"


config_by_name: Dict[str, Type[Config]] = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def get_config(env_name: str | None = None) -> Config:
    """Validated configuration object for *env_name* (raises on unknown names)."""
    return config_by_name[resolve_environment(env_name)]()
