"""Port dos tokens de leitura da API pública de uso.

O token em claro só existe na resposta de criação; aqui circula apenas o hash.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ApiReadToken:
    id: uuid.UUID
    name: str
    token_hash: str
    # Workspaces que o token pode ler; vazio não libera nada.
    workspace_ids: tuple[uuid.UUID, ...]
    created_by: uuid.UUID | None
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None

    @property
    def is_revoked(self) -> bool:
        return self.revoked_at is not None


class ApiReadTokenRepository(ABC):
    @abstractmethod
    async def add(self, token: ApiReadToken) -> ApiReadToken:
        """Grava um token novo e devolve o que ficou no banco."""

    @abstractmethod
    async def list_all(self) -> list[ApiReadToken]:
        """Todos os tokens (revogados também), do mais novo ao mais antigo."""

    @abstractmethod
    async def get_by_hash(self, token_hash: str) -> ApiReadToken | None:
        """O token com esse sha256, revogado ou não."""

    @abstractmethod
    async def revoke(self, token_id: uuid.UUID, at: datetime) -> ApiReadToken | None:
        """Marca ``revoked_at`` (se ainda não tiver); ``None`` se o token não existe."""

    @abstractmethod
    async def touch(self, token_id: uuid.UUID, at: datetime) -> None:
        """Atualiza ``last_used_at``."""
