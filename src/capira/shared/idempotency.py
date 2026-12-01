"""24-hour Idempotency-Key persistence and FastAPI middleware (Technical PRD Section 2)."""

import hashlib
import json
from datetime import datetime, timedelta, timezone

from fastapi import Request, Response
from sqlalchemy import DateTime, Integer, String, Text, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column
from starlette.middleware.base import BaseHTTPMiddleware

from capira.database import Base

MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = {"schema": "shared"}

    idempotency_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(String(256), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False, default="application/json")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


def compute_request_fingerprint(method: str, path: str, body: bytes) -> str:
    hasher = hashlib.sha256()
    hasher.update(method.upper().encode())
    hasher.update(b"|")
    hasher.update(path.encode())
    hasher.update(b"|")
    hasher.update(body)
    return hasher.hexdigest()


class IdempotencyMiddleware(BaseHTTPMiddleware):
    """Persists request/response fingerprints keyed on Idempotency-Key for 24h."""

    def __init__(self, app, session_factory: async_sessionmaker[AsyncSession], ttl_hours: int = 24):
        super().__init__(app)
        self.session_factory = session_factory
        self.ttl_hours = ttl_hours

    async def dispatch(self, request: Request, call_next):
        if request.method not in MUTATING_METHODS:
            return await call_next(request)

        key = request.headers.get("Idempotency-Key")
        if not key:
            return await call_next(request)

        body = await request.body()
        fingerprint = compute_request_fingerprint(request.method, request.url.path, body)
        now = datetime.now(timezone.utc)

        async with self.session_factory() as session:
            existing = await session.scalar(
                select(IdempotencyRecord).where(IdempotencyRecord.idempotency_key == key)
            )
            if existing is not None:
                expires_at = existing.expires_at
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
                if expires_at > now:
                    if existing.request_fingerprint != fingerprint:
                        payload = json.dumps(
                            {
                                "error": "idempotency_key_conflict",
                                "message": "Idempotency-Key was already used with a different request payload",
                            }
                        )
                        return Response(
                            content=payload,
                            status_code=409,
                            media_type="application/json",
                        )
                    return Response(
                        content=existing.response_body,
                        status_code=existing.status_code,
                        media_type=existing.content_type,
                        headers={"X-Idempotency-Replayed": "true"},
                    )
                else:
                    await session.delete(existing)
                    await session.commit()

        # Re-inject body for downstream FastAPI route handler
        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        request._receive = receive
        response = await call_next(request)

        # Read response body chunks to persist
        response_chunks = [chunk async for chunk in response.body_iterator]
        response_bytes = b"".join(response_chunks)
        content_type = response.headers.get("content-type", "application/json")

        # Only cache deterministic client/success responses (not transient 5xx)
        if response.status_code < 500:
            async with self.session_factory() as session:
                record = IdempotencyRecord(
                    idempotency_key=key,
                    request_fingerprint=fingerprint,
                    method=request.method,
                    path=request.url.path,
                    status_code=response.status_code,
                    response_body=response_bytes.decode("utf-8", errors="replace"),
                    content_type=content_type,
                    created_at=now,
                    expires_at=now + timedelta(hours=self.ttl_hours),
                )
                session.add(record)
                try:
                    await session.commit()
                except Exception:
                    await session.rollback()

        headers = dict(response.headers)
        headers.pop("content-length", None)
        return Response(
            content=response_bytes,
            status_code=response.status_code,
            headers=headers,
            media_type=content_type,
        )
