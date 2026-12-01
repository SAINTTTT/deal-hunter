"""Integration fixtures: a separate `<db>_test` database, built with the real migrations.

Never touches the development database: the tables we truncate live in the test one.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from deal_hunter.config import Settings


def _test_url() -> str:
    url = make_url(Settings().db_url())  # type: ignore[call-arg]
    assert url.database is not None
    return url.set(database=f"{url.database}_test").render_as_string(hide_password=False)


async def _create_database_if_missing(admin_url: str, name: str) -> None:
    engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        exists = await conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}
        )
        if not exists:
            await conn.execute(text(f'CREATE DATABASE "{name}"'))
    await engine.dispose()


@pytest.fixture(scope="session")
def migrated_test_url() -> str:
    url = _test_url()
    admin_url = Settings().db_url()  # type: ignore[call-arg]
    asyncio.run(_create_database_if_missing(admin_url, make_url(url).database or ""))
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")  # same migrations as production
    return url


@pytest.fixture
async def engine(migrated_test_url: str) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(migrated_test_url)
    async with eng.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE alerts, rules, cedear_underlying, price_bars, quotes, fx_snapshots, "
                "instruments RESTART IDENTITY CASCADE"
            )
        )
    yield eng
    await eng.dispose()


@pytest.fixture
def session_factory(engine: AsyncEngine) -> async_sessionmaker:  # type: ignore[type-arg]
    return async_sessionmaker(engine, expire_on_commit=False)
