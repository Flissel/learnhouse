"""Shared setup for the learning tests."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from sqlmodel import SQLModel


@pytest.fixture(autouse=True)
def _learning_mcp_absent(monkeypatch):
    """There is no learning-mcp in the tests: calls that are not mocked fail fast (connection refused)
    instead of waiting on a name lookup of ``learning-mcp``. Tests that need an answer patch ``_call``."""
    monkeypatch.setenv("LEARNING_MCP_URL", "http://127.0.0.1:9/mcp")


@pytest.fixture
async def pg_leer(engine):  # ``engine`` has already mapped JSONB to JSON
    """An empty schema of a throwaway PostgreSQL database, gone after the test even if that failed.

    ``public`` stays on the path: the extension ``vector`` puts its type there."""
    url = os.environ.get("LEARNHOUSE_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("needs LEARNHOUSE_TEST_POSTGRES_URL (postgresql+asyncpg://…, a throwaway database)")
    schema = f"test_{uuid4().hex}"
    aufsicht = create_async_engine(url, poolclass=NullPool)
    pg = create_async_engine(url, connect_args={
        "server_settings": {"search_path": f'"{schema}",public', "application_name": schema}})
    try:
        async with aufsicht.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        yield pg
    finally:
        async with aufsicht.begin() as conn:
            # A failed test may leave a transaction open; dropping the schema would wait for it forever.
            await conn.execute(
                text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = :schema"),
                {"schema": schema})
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await pg.dispose()
        await aufsicht.dispose()


@pytest.fixture
async def pg(pg_leer):
    """The same with every table. Unchecked: a table of that name in ``public`` would count as there."""
    async with pg_leer.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all, checkfirst=False)
    return pg_leer
