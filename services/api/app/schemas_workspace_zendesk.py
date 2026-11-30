"""Campos do Zendesk (gateway WSO2/APIM) nos schemas de workspace.

O consumer secret só entra: a resposta diz apenas se ele está cadastrado.
Texto vazio apaga o campo; campo omitido fica como está.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.domain.value_objects import (
    normalize_zendesk_apim_host,
    normalize_zendesk_base_path,
    normalize_zendesk_consumer_key,
    normalize_zendesk_tag,
)

ZENDESK_SECRET_MAX_LEN = 1024

# Campos que o admin do workspace pode mudar (somados a WORKSPACE_ADMIN_FIELDS).
ZENDESK_FIELDS = {
    "zendesk_apim_host",
    "zendesk_base_path",
    "zendesk_consumer_key",
    "zendesk_consumer_secret",
    "zendesk_consumer_secret_clear",
    "zendesk_tag",
}


class ZendeskFieldsIn(BaseModel):
    zendesk_apim_host: str | None = None
    zendesk_base_path: str | None = None
    zendesk_consumer_key: str | None = None
    # Só escrita: vazio/omitido mantém o atual; ``*_clear`` apaga.
    zendesk_consumer_secret: str | None = Field(
        default=None, max_length=ZENDESK_SECRET_MAX_LEN, repr=False
    )
    zendesk_consumer_secret_clear: bool = False
    zendesk_tag: str | None = None

    @field_validator("zendesk_apim_host")
    @classmethod
    def _host(cls, value: str | None) -> str | None:
        return normalize_zendesk_apim_host(value)

    @field_validator("zendesk_base_path")
    @classmethod
    def _base_path(cls, value: str | None) -> str | None:
        return normalize_zendesk_base_path(value)

    @field_validator("zendesk_consumer_key")
    @classmethod
    def _consumer_key(cls, value: str | None) -> str | None:
        return normalize_zendesk_consumer_key(value)

    @field_validator("zendesk_tag")
    @classmethod
    def _tag(cls, value: str | None) -> str | None:
        return normalize_zendesk_tag(value)

    @field_validator("zendesk_consumer_secret")
    @classmethod
    def _secret(cls, value: str | None) -> str | None:
        return (value or "").strip() or None


class ZendeskFieldsOut(BaseModel):
    zendesk_apim_host: str | None = None
    zendesk_base_path: str | None = None
    zendesk_consumer_key: str | None = None
    zendesk_tag: str | None = None
    zendesk_secret_set: bool = False
    # Com host, consumer key, secret e tag o Cappy põe a tag nos chamados.
    zendesk_active: bool = False
