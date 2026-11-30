"""Zendesk no admin de workspaces: gravar os campos e serializar sem o secret."""

from __future__ import annotations

from typing import Any

from app.application.use_cases.zendesk_ticket_tag import zendesk_config
from app.infrastructure.encryption import get_encryptor
from app.infrastructure.orm_models_workspaces import Workspace
from app.ports.ticket_tags import ZendeskConfig
from app.schemas_workspace_zendesk import ZendeskFieldsIn, ZendeskFieldsOut

_PLAIN_FIELDS = ("zendesk_apim_host", "zendesk_base_path", "zendesk_consumer_key", "zendesk_tag")


def apply_zendesk_fields(ws: Workspace, body: ZendeskFieldsIn) -> None:
    """Só mexe no que veio no corpo; secret vazio mantém o atual."""
    for name in _PLAIN_FIELDS:
        if name in body.model_fields_set:
            setattr(ws, name, getattr(body, name))
    if body.zendesk_consumer_secret_clear:
        ws.zendesk_consumer_secret_encrypted = None
    elif body.zendesk_consumer_secret:
        ws.zendesk_consumer_secret_encrypted = get_encryptor().encrypt(body.zendesk_consumer_secret)


def workspace_zendesk_config(ws: Workspace) -> ZendeskConfig | None:
    """Config pronta para chamar o gateway, ou ``None`` se incompleta."""
    encrypted = ws.zendesk_consumer_secret_encrypted
    return zendesk_config(
        apim_host=ws.zendesk_apim_host,
        base_path=ws.zendesk_base_path,
        consumer_key=ws.zendesk_consumer_key,
        consumer_secret=get_encryptor().decrypt(encrypted) if encrypted else None,
        tag=ws.zendesk_tag,
    )


def zendesk_out(ws: Workspace) -> dict[str, Any]:
    secret_set = bool(ws.zendesk_consumer_secret_encrypted)
    return ZendeskFieldsOut(
        zendesk_apim_host=ws.zendesk_apim_host,
        zendesk_base_path=ws.zendesk_base_path,
        zendesk_consumer_key=ws.zendesk_consumer_key,
        zendesk_tag=ws.zendesk_tag,
        zendesk_secret_set=secret_set,
        zendesk_active=bool(
            ws.zendesk_apim_host and ws.zendesk_consumer_key and secret_set and ws.zendesk_tag
        ),
    ).model_dump()
