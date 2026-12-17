"""SQLAlchemy: tokens de leitura da API pública de uso (``api_read_tokens``)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.orm_models_api_tokens import ApiReadToken as ApiReadTokenORM
from app.ports.api_read_tokens import ApiReadToken, ApiReadTokenRepository


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _workspace_ids(raw: object) -> tuple[uuid.UUID, ...]:
    ids: list[uuid.UUID] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            ids.append(uuid.UUID(str(item)))
        except ValueError:
            continue
    return tuple(ids)


def _to_entity(row: ApiReadTokenORM) -> ApiReadToken:
    return ApiReadToken(
        id=row.id,
        name=row.name,
        token_hash=row.token_hash,
        workspace_ids=_workspace_ids(row.workspace_ids),
        created_by=row.created_by,
        created_at=_utc(row.created_at) or datetime.now(UTC),
        last_used_at=_utc(row.last_used_at),
        revoked_at=_utc(row.revoked_at),
    )


class SQLAlchemyApiReadTokenRepository(ApiReadTokenRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, token: ApiReadToken) -> ApiReadToken:
        row = ApiReadTokenORM(
            id=token.id,
            name=token.name,
            token_hash=token.token_hash,
            workspace_ids=[str(ws_id) for ws_id in token.workspace_ids],
            created_by=token.created_by,
            created_at=token.created_at,
        )
        self._session.add(row)
        await self._session.commit()
        await self._session.refresh(row)
        return _to_entity(row)

    async def list_all(self) -> list[ApiReadToken]:
        rows = await self._session.execute(
            select(ApiReadTokenORM).order_by(ApiReadTokenORM.created_at.desc())
        )
        return [_to_entity(row) for row in rows.scalars()]

    async def get_by_hash(self, token_hash: str) -> ApiReadToken | None:
        rows = await self._session.execute(
            select(ApiReadTokenORM).where(ApiReadTokenORM.token_hash == token_hash)
        )
        row = rows.scalar_one_or_none()
        return _to_entity(row) if row else None

    async def revoke(self, token_id: uuid.UUID, at: datetime) -> ApiReadToken | None:
        row = await self._session.get(ApiReadTokenORM, token_id)
        if row is None:
            return None
        if row.revoked_at is None:
            row.revoked_at = at
            await self._session.commit()
            await self._session.refresh(row)
        return _to_entity(row)

    async def touch(self, token_id: uuid.UUID, at: datetime) -> None:
        await self._session.execute(
            update(ApiReadTokenORM).where(ApiReadTokenORM.id == token_id).values(last_used_at=at)
        )
        await self._session.commit()
