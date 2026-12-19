"""Database access: tables, engine and migrations.

``BRAIN_DATABASE_URL`` names the database, for example
``postgresql+psycopg://brain:...@localhost:56432/brain``. The composition root
creates one engine and passes it down; nothing here reads it at import time.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Callable
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from company_brain.errors import ConfigError

__all__ = [
    "DATABASE_URL_ENV",
    "MIGRATIONS",
    "alembic_config",
    "create_engine",
    "database_url",
    "loop_factory",
    "upgrade",
]

DATABASE_URL_ENV = "BRAIN_DATABASE_URL"
MIGRATIONS = Path(__file__).parent / "migrations"


def database_url(value: str | None = None) -> str:
    """The database URL, normalised to the psycopg 3 driver."""
    raw = value or os.environ.get(DATABASE_URL_ENV)
    if not raw:
        raise ConfigError(f"set {DATABASE_URL_ENV} (postgresql+psycopg://user:password@host:port/db)")
    url = make_url(raw)
    if url.get_backend_name() != "postgresql":
        raise ConfigError(f"{DATABASE_URL_ENV} must point to PostgreSQL, not {url.get_backend_name()}")
    return url.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)


def create_engine(url: str | None = None) -> AsyncEngine:
    return create_async_engine(database_url(url), pool_pre_ping=True)


def loop_factory() -> Callable[[], asyncio.AbstractEventLoop] | None:
    """psycopg's async mode does not run on Windows' default Proactor loop."""
    return asyncio.SelectorEventLoop if sys.platform == "win32" else None


def alembic_config(url: str | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    config.set_main_option("sqlalchemy.url", database_url(url).replace("%", "%%"))
    return config


def upgrade(url: str | None = None, revision: str = "head") -> None:
    """Apply migrations up to ``revision``."""
    command.upgrade(alembic_config(url), revision)
