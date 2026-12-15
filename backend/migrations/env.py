import logging
import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

# Ensure the backend package is importable.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.migration_target import (  # noqa: E402
    describe_target,
    resolve_migration_target,
    verify_connected_database,
)
from app.models.base import Base  # noqa: E402
import app.models  # noqa: E402,F401  (registers every model on Base.metadata)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

logger = logging.getLogger("alembic.env")
target_metadata = Base.metadata

# Migration target:
#   * ALEMBIC_DATABASE_URL unset -> the application's configuration (as before).
#   * ALEMBIC_DATABASE_URL set   -> a migration-only (privileged) connection,
#     validated to target exactly the expected database (wpms_leo_dev for
#     development). The Flask app never reads this variable.
# FLASK_ENV must be development / testing / production.
# The URL and password are never logged.
db_url, target_source, expected_database = resolve_migration_target(os.getenv("FLASK_ENV"))
logger.info(describe_target(db_url, target_source))


def run_migrations_offline() -> None:
    context.configure(
        url=db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(db_url, poolclass=pool.NullPool, hide_parameters=True)
    try:
        with connectable.connect() as connection:
            verify_connected_database(connection, expected_database)
            if connection.in_transaction():
                connection.commit()  # end the check's implicit transaction cleanly
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
