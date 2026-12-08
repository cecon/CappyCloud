"""Token do provedor git para as operações do sandbox.

A fila (``sandbox_sync_queue``) guarda só o ``provider_id``: o token em claro
nunca é gravado no banco. O watchdog decifra o token na hora de chamar o
sandbox, então trocar o PAT no admin vale também para itens já enfileirados.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.encryption import get_encryptor
from app.infrastructure.orm_models import GitProvider


async def provider_token(
    session: AsyncSession, provider_id: uuid.UUID | str | None
) -> tuple[str, str, str]:
    """Devolve (token_em_claro, provider_type, base_url); token vazio se não houver."""
    if not provider_id:
        return "", "", ""
    try:
        provider = await session.get(GitProvider, uuid.UUID(str(provider_id)))
    except ValueError:
        return "", "", ""
    if not provider:
        return "", "", ""
    token = ""
    if provider.token_encrypted:
        try:
            token = get_encryptor().decrypt(provider.token_encrypted)
        except Exception:
            token = ""
    return token, provider.provider_type, provider.base_url or ""


async def with_git_credentials(session: AsyncSession, payload: dict[str, Any]) -> dict[str, Any]:
    """Payload enviado ao sandbox: troca ``provider_id`` pelo token do provedor.

    Itens antigos, que já trazem ``token``, seguem como estão.
    """
    if "provider_id" not in payload:
        return payload
    resolved = {k: v for k, v in payload.items() if k != "provider_id"}
    if resolved.get("token"):
        return resolved
    token, provider_type, base_url = await provider_token(session, payload["provider_id"])
    if token:
        resolved["token"] = token
        resolved.setdefault("provider_type", provider_type)
        resolved.setdefault("base_url", base_url)
    return resolved
