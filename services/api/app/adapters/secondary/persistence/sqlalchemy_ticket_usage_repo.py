"""SQLAlchemy: uso por ticket somado por workspace, ticket, conversa e modelo."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.orm_models import Conversation, Message
from app.infrastructure.orm_models_workspaces import Workspace
from app.ports.ticket_usage import TicketUsageRepository, TicketUsageSlice


def _utc(value: datetime) -> datetime:
    """SQLite devolve datas sem fuso; no banco elas já estão em UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _as_float(value: Any) -> float:
    return float(value) if isinstance(value, Decimal) else float(value or 0)


class SQLAlchemyTicketUsageRepository(TicketUsageRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def workspace_names(self, workspace_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
        if not workspace_ids:
            return {}
        rows = await self._session.execute(
            select(Workspace.id, Workspace.name).where(Workspace.id.in_(list(workspace_ids)))
        )
        return {row.id: row.name for row in rows}

    async def list_ticket_slices(
        self, workspace_ids: Sequence[uuid.UUID], start: datetime, end: datetime
    ) -> list[TicketUsageSlice]:
        if not workspace_ids:
            return []
        stmt = (
            select(
                Conversation.workspace_id,
                Conversation.ticket_number,
                Message.conversation_id,
                Message.model_used,
                func.sum(case((Message.role == "user", 1), else_=0)).label("questions"),
                func.sum(Message.prompt_tokens).label("prompt_tokens"),
                func.sum(Message.completion_tokens).label("completion_tokens"),
                func.sum(func.coalesce(Message.cache_read_tokens, 0)).label("cache_read"),
                func.sum(func.coalesce(Message.cache_write_tokens, 0)).label("cache_write"),
                func.sum(Message.cost_usd).label("cost_usd"),
                func.min(Message.created_at).label("first_at"),
                func.max(Message.created_at).label("last_at"),
            )
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Conversation.workspace_id.in_(list(workspace_ids)),
                Conversation.ticket_number.is_not(None),
                func.trim(Conversation.ticket_number) != "",
                Message.created_at >= start,
                Message.created_at < end,
            )
            .group_by(
                Conversation.workspace_id,
                Conversation.ticket_number,
                Message.conversation_id,
                Message.model_used,
            )
        )
        rows = await self._session.execute(stmt)
        return [
            TicketUsageSlice(
                workspace_id=row.workspace_id,
                ticket_number=row.ticket_number,
                conversation_id=row.conversation_id,
                model=row.model_used,
                questions=int(row.questions or 0),
                prompt_tokens=int(row.prompt_tokens or 0),
                completion_tokens=int(row.completion_tokens or 0),
                cache_read_tokens=int(row.cache_read or 0),
                cache_write_tokens=int(row.cache_write or 0),
                cost_usd=_as_float(row.cost_usd),
                first_at=_utc(row.first_at),
                last_at=_utc(row.last_at),
            )
            for row in rows
        ]
