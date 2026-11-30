"""Agenda a tag no chamado do Zendesk ao criar a conversa (segundo plano)."""

from __future__ import annotations

import logging

from fastapi import BackgroundTasks

from app.adapters.primary.http.admin_workspaces_zendesk import workspace_zendesk_config
from app.application.use_cases.zendesk_ticket_tag import TagTicketOnConversationStart
from app.infrastructure.orm_models_workspaces import Workspace
from app.ports.ticket_tags import TicketTagger

log = logging.getLogger(__name__)


def schedule_ticket_tag(
    background: BackgroundTasks | None,
    tagger: TicketTagger | None,
    ws: Workspace,
    ticket_number: str | None,
) -> bool:
    """``True`` se agendou. Nunca levanta exceção: a conversa já foi criada."""
    if background is None or tagger is None or not ticket_number:
        return False
    try:
        config = workspace_zendesk_config(ws)
    except Exception as exc:
        log.warning("Zendesk: config do workspace %s ilegível: %s", ws.slug, type(exc).__name__)
        return False
    if config is None:
        return False
    background.add_task(TagTicketOnConversationStart(tagger).execute, config, ticket_number)
    return True
