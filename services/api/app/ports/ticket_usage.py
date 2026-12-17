"""Port de leitura do uso por ticket (API pública de uso).

O adapter devolve fatias já somadas por workspace, ticket, conversa e modelo;
o use case junta as fatias em uma linha por ticket e workspace.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class TicketUsageSlice:
    """Soma das mensagens de uma conversa com um mesmo ``model_used`` no período."""

    workspace_id: uuid.UUID
    ticket_number: str
    conversation_id: uuid.UUID
    # ``None`` nas mensagens do usuário (e nas do agente sem modelo registrado).
    model: str | None
    questions: int
    prompt_tokens: int
    completion_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float
    first_at: datetime
    last_at: datetime


class TicketUsageRepository(ABC):
    @abstractmethod
    async def workspace_names(self, workspace_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
        """Nome de cada workspace que ainda existe entre os pedidos."""

    @abstractmethod
    async def list_ticket_slices(
        self, workspace_ids: Sequence[uuid.UUID], start: datetime, end: datetime
    ) -> list[TicketUsageSlice]:
        """Mensagens com ``start <= created_at < end`` de conversas com ticket desses workspaces."""
