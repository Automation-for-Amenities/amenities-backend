
"""Alembic environment.

Sync on purpose: migrations don't need async.
The application may use aiosqlite, while Alembic uses sqlite3.

Override the URL with:
    alembic -x url=<sqlalchemy-url> ...
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.infrastructure.database.base import Base, UTCDateTime

# Import every model module so its tables are registered on Base.metadata.
import app.domains.administration.models  # noqa: F401
import app.domains.orders.drafts.models  # noqa: F401
import app.domains.orders.orders.models  # noqa: F401
import app.domains.identity.models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def render_item(type_, obj, autogen_context):
    """Keep migrations independent of app code."""
    if type_ == "type" and isinstance(obj, UTCDateTime):
        autogen_context.imports.add("import sqlalchemy as sa")
        return "sa.DateTime(timezone=True)"
    return False


def _url() -> str:
    override = context.get_x_argument(as_dictionary=True).get("url")

    if override:
        url = override
    else:
        from app.config import get_settings
        url = get_settings().DATABASE_URL

    # Alembic uses synchronous SQLite driver.
    return url.replace(
        "sqlite+aiosqlite://",
        "sqlite://",
        1
    )


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        render_item=render_item,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})

    section["sqlalchemy.url"] = _url().replace("%", "%%")

    engine = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            render_item=render_item,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
