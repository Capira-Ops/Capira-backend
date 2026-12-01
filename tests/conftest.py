"""Shared pytest fixtures providing isolated DB + simulated Stellar/Soroban runtime per test."""

import pytest
from httpx import ASGITransport, AsyncClient

from capira.config import Settings
from capira.container import AppRuntime, create_runtime
from capira.database import init_db
from capira.main import create_app


@pytest.fixture
async def runtime() -> AppRuntime:
    settings = Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        environment="test",
        stellar_mode="simulated",
    )
    rt = create_runtime(settings)
    await init_db(rt.engine)
    yield rt
    await rt.engine.dispose()


@pytest.fixture
async def client(runtime: AppRuntime):
    app = create_app(settings=runtime.settings, runtime=runtime)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
