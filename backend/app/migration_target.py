"""
Database target for Alembic migrations — used ONLY by ``migrations/env.py``.

The Flask application never imports this module and never reads
``ALEMBIC_DATABASE_URL``, so the application keeps using its own
least-privilege account (SELECT/INSERT/UPDATE/DELETE).

Behaviour
---------
* ``ALEMBIC_DATABASE_URL`` absent -> unchanged: the application
  configuration is used (``get_database_url``), which reads the private
  environment file for development/production.
* ``ALEMBIC_DATABASE_URL`` present -> that URL is used for migrations
  only, after validation:
    - FLASK_ENV must be valid; the override is refused for ``testing``.
    - it must be a MySQL URL whose database name is exactly the expected
      one (``wpms_leo_dev`` for development; production must name its
      database explicitly in ``ALEMBIC_EXPECTED_DATABASE``);
    - URL query options that could redirect the connection to another
      database (``db``, ``read_default_file``, ``init_command`` ...) are
      refused;
    - after connecting, ``SELECT DATABASE()`` must return the expected
      name before any migration runs.
  The private environment file is NOT read in this mode.

Error messages never contain the URL, user name or password.
"""
from __future__ import annotations

import os
from typing import Mapping, Optional, Tuple

from sqlalchemy.engine import URL, make_url

from .config import get_database_url, resolve_environment

OVERRIDE_VAR = "ALEMBIC_DATABASE_URL"
EXPECTED_DATABASE_VAR = "ALEMBIC_EXPECTED_DATABASE"

# Fixed expected database per environment (production must be explicit).
EXPECTED_DATABASES = {"development": "wpms_leo_dev"}

# Only harmless connection options are accepted in the override URL.
_ALLOWED_QUERY_KEYS = frozenset({
    "charset", "ssl_ca", "ssl_cert", "ssl_key", "ssl_verify_cert",
    "ssl_verify_identity", "ssl_disabled", "connect_timeout",
})

SOURCE_APP_CONFIG = "application configuration"
SOURCE_OVERRIDE = OVERRIDE_VAR


class MigrationTargetError(ValueError):
    """Unsafe or invalid migration target. Message never includes secrets."""


def _expected_database(env: str, environ: Mapping[str, str]) -> str:
    if env == "production":
        expected = (environ.get(EXPECTED_DATABASE_VAR) or "").strip()
        if not expected:
            raise MigrationTargetError(
                f"{OVERRIDE_VAR} with FLASK_ENV=production also requires "
                f"{EXPECTED_DATABASE_VAR} to name the target database explicitly."
            )
        return expected
    return EXPECTED_DATABASES[env]


def resolve_migration_target(
    env_name: Optional[str] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> Tuple[URL, str, Optional[str]]:
    """Return ``(url, source, expected_database)`` for Alembic.

    ``expected_database`` is None when the application configuration is
    used (existing behaviour, no extra checks).
    """
    environ = os.environ if environ is None else environ
    env = resolve_environment(env_name if env_name is not None else environ.get("FLASK_ENV"))

    raw = environ.get(OVERRIDE_VAR)
    if raw is None or not raw.strip():
        return make_url(get_database_url(env)), SOURCE_APP_CONFIG, None

    if env == "testing":
        raise MigrationTargetError(f"{OVERRIDE_VAR} is not allowed with FLASK_ENV=testing.")

    try:
        url = make_url(raw.strip())
    except Exception:
        # "from None": never let the original exception (which can contain
        # the raw URL and password) appear in a traceback.
        raise MigrationTargetError(f"{OVERRIDE_VAR} is not a valid database URL.") from None

    if url.get_backend_name() != "mysql":
        raise MigrationTargetError(f"{OVERRIDE_VAR} must be a MySQL URL (mysql+pymysql://...).")

    unsafe_keys = sorted(set(url.query) - _ALLOWED_QUERY_KEYS)
    if unsafe_keys:
        raise MigrationTargetError(
            f"{OVERRIDE_VAR} contains unsupported option(s): {', '.join(unsafe_keys)}. "
            f"Allowed: {', '.join(sorted(_ALLOWED_QUERY_KEYS))}."
        )

    expected = _expected_database(env, environ)
    if url.database != expected:
        shown = url.database if url.database else "(none)"
        raise MigrationTargetError(
            f"{OVERRIDE_VAR} targets database {shown!r}, but FLASK_ENV={env} migrations "
            f"must target {expected!r}. Nothing was changed."
        )

    return url, SOURCE_OVERRIDE, expected


def verify_connected_database(connection, expected: Optional[str]) -> None:
    """After connecting, confirm the server-side current database.

    Guards against anything that could switch databases after the URL
    check (server defaults, proxies). No-op when ``expected`` is None.
    """
    if expected is None:
        return
    actual = connection.exec_driver_sql("SELECT DATABASE()").scalar()
    if actual != expected:
        raise MigrationTargetError(
            f"Connected database is {actual!r}, expected {expected!r}. Migration aborted."
        )


def describe_target(url: URL, source: str) -> str:
    """Log-safe description: database name and source only (no host, user or password)."""
    return f"Alembic target: database {url.database!r} via {source}"
