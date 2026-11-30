"""Tag no chamado do Zendesk quando a conversa abre com o número do chamado.

Roda em segundo plano depois da resposta: nada aqui pode derrubar ou atrasar a
criação da conversa, então toda falha vira só uma linha de log.
"""

from __future__ import annotations

import logging

from app.domain.value_objects import DEFAULT_ZENDESK_BASE_PATH, zendesk_ticket_id
from app.ports.ticket_tags import TicketTagger, ZendeskConfig

log = logging.getLogger(__name__)


def zendesk_config(
    *,
    apim_host: str | None,
    base_path: str | None,
    consumer_key: str | None,
    consumer_secret: str | None,
    tag: str | None,
) -> ZendeskConfig | None:
    """Config ativa com host, consumer key, secret e tag; base path vazio = padrão."""
    if not (apim_host and consumer_key and consumer_secret and tag):
        return None
    return ZendeskConfig(
        apim_host=apim_host,
        base_path=base_path or DEFAULT_ZENDESK_BASE_PATH,
        consumer_key=consumer_key,
        consumer_secret=consumer_secret,
        tag=tag,
    )


class TagTicketOnConversationStart:
    def __init__(self, tagger: TicketTagger) -> None:
        self._tagger = tagger

    async def execute(self, config: ZendeskConfig, ticket_number: str | None) -> bool:
        """``True`` se a tag foi gravada agora; nunca levanta exceção."""
        ticket_id = zendesk_ticket_id(ticket_number)
        if ticket_id is None:
            log.info("Zendesk: chamado %r não é numérico; tag não enviada.", ticket_number)
            return False
        try:
            added = await self._tagger.add_tag(config, ticket_id, config.tag)
        except Exception as exc:
            log.warning(
                "Zendesk: falha ao adicionar a tag %s no chamado %s: %s: %s",
                config.tag,
                ticket_id,
                type(exc).__name__,
                exc,
            )
            return False
        if added:
            log.info("Zendesk: tag %s adicionada no chamado %s.", config.tag, ticket_id)
        else:
            log.info("Zendesk: chamado %s já tinha a tag %s.", ticket_id, config.tag)
        return added
