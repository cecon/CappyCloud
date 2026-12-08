"""Git Providers HTTP router — CRUD de provedores git com tokens criptografados."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.primary.http.deps import get_db_session
from app.adapters.primary.http.deps_auth import require_super_admin
from app.domain.entities import User
from app.infrastructure.encryption import get_encryptor
from app.infrastructure.orm_models import GitProvider, Sandbox, SandboxSyncQueue
from app.schemas import GitProviderCreate, GitProviderOut, GitProviderTokenUpdate

router = APIRouter(prefix="/git-providers", tags=["git-providers"])


async def _enqueue_git_auth_for_all_sandboxes(
    session: AsyncSession,
    provider: GitProvider,
    plain_token: str,
) -> None:
    """Enfileira update_git_auth para todos os sandboxes ativos.

    A fila guarda só o ``provider_id``; o watchdog decifra o token na hora.
    """
    if not plain_token:
        return
    rows = await session.execute(select(Sandbox).where(Sandbox.status == "active"))
    sandboxes = list(rows.scalars())
    for sb in sandboxes:
        session.add(
            SandboxSyncQueue(
                id=uuid.uuid4(),
                sandbox_id=sb.id,
                operation="update_git_auth",
                payload={
                    "provider_id": str(provider.id),
                    "provider_type": provider.provider_type,
                    "base_url": provider.base_url or "",
                },
                priority=1,
            )
        )


@router.get("", response_model=list[GitProviderOut])
async def list_git_providers(
    _current: Annotated[User, Depends(require_super_admin)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[GitProviderOut]:
    rows = await session.execute(select(GitProvider).order_by(GitProvider.created_at))
    return [GitProviderOut.model_validate(r) for r in rows.scalars()]


@router.post("", response_model=GitProviderOut, status_code=201)
async def create_git_provider(
    body: GitProviderCreate,
    _current: Annotated[User, Depends(require_super_admin)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> GitProviderOut:
    enc = get_encryptor()
    provider = GitProvider(
        id=uuid.uuid4(),
        name=body.name,
        provider_type=body.provider_type,
        base_url=body.base_url,
        org_or_project=body.org_or_project,
        token_encrypted=enc.encrypt(body.token) if body.token else "",
    )
    session.add(provider)
    await session.flush()
    await _enqueue_git_auth_for_all_sandboxes(session, provider, body.token)
    await session.commit()
    await session.refresh(provider)
    return GitProviderOut.model_validate(provider)


@router.patch("/{provider_id}/token", response_model=GitProviderOut)
async def update_token(
    provider_id: uuid.UUID,
    body: GitProviderTokenUpdate,
    _current: Annotated[User, Depends(require_super_admin)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> GitProviderOut:
    provider = await session.get(GitProvider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider não encontrado")
    token = body.token.strip()
    if not token:
        raise HTTPException(status_code=422, detail="Token obrigatorio")
    provider.token_encrypted = get_encryptor().encrypt(token)
    await _enqueue_git_auth_for_all_sandboxes(session, provider, token)
    await session.commit()
    await session.refresh(provider)
    return GitProviderOut.model_validate(provider)


@router.delete("/{provider_id}", status_code=204)
async def delete_git_provider(
    provider_id: uuid.UUID,
    _current: Annotated[User, Depends(require_super_admin)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    provider = await session.get(GitProvider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider não encontrado")
    await session.delete(provider)
    await session.commit()
