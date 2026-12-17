"""Fakes em memória da API pública de uso: tokens de leitura e uso por ticket."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from app.ports.api_read_tokens import ApiReadToken, ApiReadTokenRepository
from app.ports.ticket_usage import TicketUsageRepository, TicketUsageSlice


class InMemoryApiReadTokenRepository(ApiReadTokenRepository):
    def __init__(self) -> None:
        self.tokens: dict[uuid.UUID, ApiReadToken] = {}

    async def add(self, token: ApiReadToken) -> ApiReadToken:
        if any(t.token_hash == token.token_hash for t in self.tokens.values()):
            raise ValueError("token_hash duplicado")
        self.tokens[token.id] = token
        return token

    async def list_all(self) -> list[ApiReadToken]:
        return sorted(self.tokens.values(), key=lambda t: t.created_at, reverse=True)

    async def get_by_hash(self, token_hash: str) -> ApiReadToken | None:
        return next((t for t in self.tokens.values() if t.token_hash == token_hash), None)

    async def revoke(self, token_id: uuid.UUID, at: datetime) -> ApiReadToken | None:
        token = self.tokens.get(token_id)
        if token is None:
            return None
        if token.revoked_at is None:
            token = self.tokens[token_id] = replace(token, revoked_at=at)
        return token

    async def touch(self, token_id: uuid.UUID, at: datetime) -> None:
        if token_id in self.tokens:
            self.tokens[token_id] = replace(self.tokens[token_id], last_used_at=at)


@dataclass(frozen=True)
class UsageMessage:
    """Mensagem crua, como na tabela ``messages``."""

    conversation_id: uuid.UUID
    role: str
    created_at: datetime
    model: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    cost_usd: float = 0.0


class InMemoryTicketUsageRepository(TicketUsageRepository):
    def __init__(self) -> None:
        self.workspaces: dict[uuid.UUID, str] = {}
        # conversa → (workspace, ticket)
        self.conversations: dict[uuid.UUID, tuple[uuid.UUID, str | None]] = {}
        self.messages: list[UsageMessage] = []

    def add_conversation(
        self,
        conversation_id: uuid.UUID,
        workspace_id: uuid.UUID,
        ticket: str | None,
        *messages: UsageMessage,
    ) -> None:
        self.conversations[conversation_id] = (workspace_id, ticket)
        self.messages.extend(messages)

    async def workspace_names(self, workspace_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
        return {
            ws_id: self.workspaces[ws_id] for ws_id in workspace_ids if ws_id in self.workspaces
        }

    async def list_ticket_slices(
        self, workspace_ids: Sequence[uuid.UUID], start: datetime, end: datetime
    ) -> list[TicketUsageSlice]:
        wanted = set(workspace_ids)
        groups: dict[tuple[uuid.UUID, str, uuid.UUID, str | None], list[UsageMessage]] = {}
        for msg in self.messages:
            ws_id, ticket = self.conversations.get(msg.conversation_id, (None, None))
            if ws_id not in wanted or not ticket or not ticket.strip():
                continue
            if not start <= msg.created_at < end:
                continue
            key = (ws_id, ticket, msg.conversation_id, msg.model)
            groups.setdefault(key, []).append(msg)
        return [
            TicketUsageSlice(
                workspace_id=ws_id,
                ticket_number=ticket,
                conversation_id=conv_id,
                model=model,
                questions=sum(1 for m in msgs if m.role == "user"),
                prompt_tokens=sum(m.prompt_tokens for m in msgs),
                completion_tokens=sum(m.completion_tokens for m in msgs),
                cache_read_tokens=sum(m.cache_read_tokens or 0 for m in msgs),
                cache_write_tokens=sum(m.cache_write_tokens or 0 for m in msgs),
                cost_usd=sum(m.cost_usd for m in msgs),
                first_at=min(m.created_at for m in msgs),
                last_at=max(m.created_at for m in msgs),
            )
            for (ws_id, ticket, conv_id, model), msgs in groups.items()
        ]
