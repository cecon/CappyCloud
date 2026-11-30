"""Port para adicionar uma tag num chamado do Zendesk (via gateway WSO2/APIM)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ZendeskConfig:
    """Config completa do workspace; o consumer secret já vem descriptografado."""

    apim_host: str
    base_path: str
    consumer_key: str
    consumer_secret: str = field(repr=False)
    tag: str


class TicketTagger(ABC):
    @abstractmethod
    async def add_tag(self, config: ZendeskConfig, ticket_id: int, tag: str) -> bool:
        """Acrescenta ``tag`` ao chamado mantendo as que já existem.

        ``True`` se gravou, ``False`` se a tag já estava lá. Levanta exceção em
        falha de rede, autenticação ou resposta de erro.
        """
