"""Database engine, session management, and exact Decimal column type.

Supports PostgreSQL with strict schema-per-module boundaries AND SQLite in-memory/file
databases for zero-dependency tests and local development without any float conversion.
"""

import uuid
from collections.abc import AsyncGenerator
from decimal import Decimal

from sqlalchemy import Numeric, String, TypeDecorator, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

MODULE_SCHEMAS = (
    "shared",
    "asset_lifecycle",
    "compliance",
    "corporate_actions",
    "disbursement",
    "accounting",
)


class ExactNumeric(TypeDecorator):
    """Stores NUMERIC(38, 18) on PostgreSQL and exact Decimal strings on SQLite."""

    impl = Numeric(38, 18, asdecimal=True)
    cache_ok = True

    def __init__(self, precision: int = 38, scale: int = 18):
        super().__init__()
        self.precision = precision
        self.scale = scale

    def load_dialect_impl(self, dialect):
        if dialect.name == "sqlite":
            return dialect.type_descriptor(String(64))
        return dialect.type_descriptor(Numeric(self.precision, self.scale, asdecimal=True))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, float):
            raise TypeError("Float values are prohibited in ExactNumeric columns")
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
        if dialect.name == "sqlite":
            return format(dec, "f")
        return dec

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, Decimal):
            return value
        return Decimal(str(value))


class GUID(TypeDecorator):
    """Platform-independent UUID column (native UUID on PostgreSQL, CHAR(36) on SQLite)."""

    impl = String(36)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PG_UUID(as_uuid=True))
        return dialect.type_descriptor(String(36))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        uid = value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
        if dialect.name == "postgresql":
            return uid
        return str(uid)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


class Base(DeclarativeBase):
    pass


def build_engine(database_url: str, *, echo: bool = False) -> AsyncEngine:
    is_sqlite = database_url.startswith("sqlite")
    kwargs: dict = {"echo": echo, "future": True}
    if is_sqlite:
        kwargs["execution_options"] = {
            "schema_translate_map": {schema: None for schema in MODULE_SCHEMAS}
        }
    return create_async_engine(database_url, **kwargs)


def build_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def init_db(engine: AsyncEngine) -> None:
    is_postgres = engine.dialect.name == "postgresql"
    async with engine.begin() as conn:
        if is_postgres:
            for schema in MODULE_SCHEMAS:
                await conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        await conn.run_sync(Base.metadata.create_all)


async def get_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession, None]:
    async with session_factory() as session:
        yield session
